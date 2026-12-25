"""Main loop: spot new WBNB pairs, wait for liquidity, filter scams, buy,
then sell on take-profit / stop-loss / max duration."""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from sniper import safety
from sniper.chain import Chain, NewPair, TxResult
from sniper.config import Config
from sniper.strategy import Book, Position, exit_reason, liquidity_verdict

logger = logging.getLogger("sniper")

GAS_RESERVE_BNB = 0.003      # kept aside for the sell + approve transactions
MAX_NEW_PAIRS_PER_TICK = 60  # don't fall behind if the node lagged
HEARTBEAT_SECONDS = 30
MAX_SELL_ATTEMPTS = 5
LIQUIDITY_CHECK_SECONDS = 6   # per watched pair, spares the free RPC node
PAPER_GAS_UNITS = 400_000   # buy + approve + sell, typical on PancakeSwap


@dataclass
class Watched:
    pair: NewPair
    until: float
    next_check: float = 0.0


class Engine:
    def __init__(self, config: Config, chain: Chain, book_path: Path,
                 license_ok: Callable[[], bool] = lambda: True,
                 safety_check: Callable[..., safety.SafetyResult] | None = None,
                 clock: Callable[[], float] = time.time):
        self.config = config
        self.chain = chain
        self.book_path = book_path
        self.book = Book.load(book_path)
        self.license_ok = license_ok
        self.safety_check = safety_check or (
            lambda token, pair, max_buy, max_sell: safety.full_check(
                chain, token, pair, config.buy_amount_bnb, max_buy, max_sell
            )
        )
        self.clock = clock
        self.watch: dict[str, Watched] = {}
        self.next_index = 0
        self._last_heartbeat = 0.0
        self.paper = config.dry_run

    # --- setup --------------------------------------------------------------
    def start(self) -> None:
        block = self.chain.connect()
        # Start from NOW: old pairs are never bought.
        self.next_index = self.chain.pair_count()
        logger.info("Connecte a BNB Chain (bloc %s). Surveillance des nouvelles paires PancakeSwap...", block)
        if self.paper:
            logger.info("Mode DEMONSTRATION : achats et ventes simules avec les vrais prix, aucun BNB depense.")
        else:
            logger.warning("Mode REEL : wallet %s — solde %.4f BNB.", self.chain.address, self.chain.bnb_balance())
        if self.book.positions:
            logger.info("%d position(s) reprise(s) depuis la derniere session.", len(self.book.positions))

    # --- one iteration ------------------------------------------------------
    def tick(self) -> None:
        # Selling what is held comes first, and a network hiccup in one step
        # never skips the others.
        for step in (self._manage_positions, self._discover, self._entries_if_allowed,
                     self._expire_watchlist, self._heartbeat):
            try:
                step()
            except Exception as error:  # noqa: BLE001
                logger.warning("Probleme reseau/blockchain (%s), on continue : %s", step.__name__.strip("_"), error)

    def _entries_if_allowed(self) -> None:
        if self._can_buy():
            self._try_entries()

    def run_forever(self, should_stop: Callable[[], bool] = lambda: False) -> None:
        while not should_stop():
            started = self.clock()
            try:
                self.tick()
            except Exception as error:  # noqa: BLE001 — a hiccup must not kill the bot
                logger.warning("Probleme inattendu, on continue : %s", error)
            elapsed = self.clock() - started
            time.sleep(max(0.2, self.config.poll_seconds - elapsed))

    # --- steps --------------------------------------------------------------
    def _discover(self) -> None:
        count = self.chain.pair_count()
        if count - self.next_index > MAX_NEW_PAIRS_PER_TICK:
            self.next_index = count - MAX_NEW_PAIRS_PER_TICK
        for index in range(self.next_index, count):
            try:
                pair = self.chain.new_pair(index)
            except Exception as error:  # noqa: BLE001
                logger.debug("Paire %s illisible : %s", index, error)
                continue
            if pair is None or pair.token in self.book.seen_tokens or pair.token in self.watch:
                continue
            self.watch[pair.token] = Watched(pair, self.clock() + self.config.watch_window_minutes * 60)
            logger.info("Nouvelle paire BNB : %s (en attente de liquidite)", pair.token)
        self.next_index = count

    def _can_buy(self) -> bool:
        if not self.license_ok():
            return False
        if len(self.book.positions) >= self.config.max_open_positions:
            return False
        if self.book.daily_loss_reached(self.config.daily_loss_limit_bnb):
            return False
        if not self.paper and self.chain.bnb_balance() < self.config.buy_amount_bnb + GAS_RESERVE_BNB:
            return False
        return True

    def _try_entries(self) -> None:
        for token, watched in list(self.watch.items()):
            if len(self.book.positions) >= self.config.max_open_positions:
                return
            if self.clock() < watched.next_check:
                continue
            watched.next_check = self.clock() + LIQUIDITY_CHECK_SECONDS
            try:
                liquidity = self.chain.bnb_liquidity(watched.pair)
            except Exception as error:  # noqa: BLE001
                logger.debug("Liquidite illisible pour %s : %s", token, error)
                continue
            if liquidity_verdict(liquidity, self.config.min_liquidity_bnb, self.config.max_liquidity_bnb):
                continue  # keep watching until the window ends
            del self.watch[token]
            self.book.remember(token)
            verdict = self.safety_check(
                token, watched.pair.pair, self.config.max_buy_tax_percent, self.config.max_sell_tax_percent
            )
            if not verdict.ok:
                logger.info("Ignore %s : %s", token, verdict.reason)
                self._save()
                continue
            self._buy(watched.pair, liquidity, verdict)

    def _buy(self, pair: NewPair, liquidity: float, verdict: safety.SafetyResult) -> None:
        token = pair.token
        symbol, decimals = self.chain.token_meta(token)
        amount_bnb = self.config.buy_amount_bnb
        if self.paper:
            expected = self.chain.quote_buy(token, amount_bnb)
            amount = int(expected * (1 - (verdict.buy_tax or 0) / 100))
            tx = "simulation"
        else:
            before = self.chain.token_balance(token)
            try:
                result = self.chain.buy(token, amount_bnb, self.config.slippage_percent, verdict.buy_tax or 0.0)
            except Exception as error:  # noqa: BLE001 — e.g. sent, but the receipt timed out
                logger.warning("Achat %s : reponse du reseau incertaine (%s), verification du wallet...", symbol, error)
                result = None
            if result is not None and not result.ok:
                logger.warning("Achat %s echoue : %s (tx %s)", symbol, result.detail, result.tx_hash)
                self._save()
                return
            # Whatever the network said, the wallet tells the truth: tokens
            # that arrived are tracked (and will be sold), never forgotten.
            amount = self._balance_after_buy(token, before)
            tx = result.tx_hash if result is not None else "inconnue (verifiee par le solde)"
        if amount <= 0:
            logger.warning("Achat %s : aucun token recu, position ignoree.", symbol)
            self._save()
            return
        self.book.positions[token] = Position(
            token=token, pair=pair.pair, symbol=symbol, decimals=decimals, amount=amount,
            cost_bnb=amount_bnb, opened_at=self.clock(), paper=self.paper, buy_tx=tx,
            sell_tax=verdict.sell_tax or 0.0,
        )
        logger.info(
            "%sACHAT %s (%s) pour %g BNB (liquidite %.2f BNB, taxes %s%%/%s%%) — tx %s",
            "[SIMULATION] " if self.paper else "", symbol, token, amount_bnb, liquidity,
            _fmt(verdict.buy_tax), _fmt(verdict.sell_tax), tx,
        )
        self._save()

    def _balance_after_buy(self, token: str, before: int) -> int:
        for attempt in range(6):
            try:
                amount = self.chain.token_balance(token) - before
                if amount > 0 or attempt == 5:
                    return amount
            except Exception:  # noqa: BLE001
                pass
            time.sleep(5)
        return 0

    def _position_value(self, position: Position) -> float:
        value = self.chain.quote_sell(position.token, position.amount)
        return value * (1 - position.sell_tax / 100)

    def _manage_positions(self) -> None:
        for token, position in list(self.book.positions.items()):
            try:
                value = self._position_value(position)
            except Exception as error:  # noqa: BLE001 — pool removed (rug) or node hiccup
                logger.warning("Prix illisible pour %s : %s", position.symbol, error)
                value = 0.0 if self.clock() - position.opened_at > self.config.max_hold_minutes * 60 else None
                if value is None:
                    continue
            pnl = position.pnl_percent(value)
            if pnl > position.peak_pnl:
                if (self.config.trailing_distance_percent and pnl >= self.config.trailing_activate_percent
                        and position.peak_pnl < self.config.trailing_activate_percent):
                    logger.info("Stop suiveur active pour %s (%+.1f%%)", position.symbol, pnl)
                position.peak_pnl = pnl
                self._save()
            reason = exit_reason(
                position, value, self.clock(), self.config.take_profit_percent,
                self.config.stop_loss_percent, self.config.max_hold_minutes,
                self.config.trailing_activate_percent, self.config.trailing_distance_percent,
            )
            if reason:
                self._sell(position, value, reason)

    def _sell(self, position: Position, value: float, reason: str) -> None:
        if position.paper:
            # Count the network fees a real buy + approve + sell would cost.
            received = value - self._paper_gas_bnb()
            tx = "simulation"
        else:
            before = self.chain.bnb_balance()
            try:
                result = self.chain.sell(position.token, position.amount, self.config.slippage_percent,
                                         position.sell_tax)
            except Exception as error:  # noqa: BLE001 — revert at gas estimate, node hiccup...
                result = TxResult(False, "", str(error)[:120])
            if not result.ok:
                position.sell_failures += 1
                if position.sell_failures >= MAX_SELL_ATTEMPTS:
                    # Token can't be sold (rug pull / blocked token): stop retrying.
                    logger.error(
                        "Vente %s impossible apres %d essais : token invendable (arnaque probable). "
                        "Position abandonnee, perte comptee : %.5f BNB.",
                        position.symbol, MAX_SELL_ATTEMPTS, position.cost_bnb,
                    )
                    self.book.record_close(-position.cost_bnb)
                    del self.book.positions[position.token]
                else:
                    logger.warning("Vente %s echouee (%s), nouvel essai au prochain tour.", position.symbol, result.detail)
                self._save()
                return
            received = self.chain.bnb_balance() - before
            tx = result.tx_hash
        pnl = received - position.cost_bnb
        self.book.record_close(pnl)
        del self.book.positions[position.token]
        logger.info(
            "%sVENTE %s — %s : %+.5f BNB (%+.1f%%) | resultat du jour %+.5f BNB — tx %s",
            "[SIMULATION] " if position.paper else "", position.symbol, reason, pnl,
            position.pnl_percent(received), self.book.realised_bnb, tx,
        )
        if self.book.daily_loss_reached(self.config.daily_loss_limit_bnb):
            logger.warning("Perte max du jour atteinte : plus aucun achat aujourd'hui (les ventes continuent).")
        self._save()

    def _paper_gas_bnb(self) -> float:
        try:
            return self.chain.w3.eth.gas_price * PAPER_GAS_UNITS / 1e18
        except Exception:  # noqa: BLE001
            return 0.0001

    def _expire_watchlist(self) -> None:
        now = self.clock()
        for token, watched in list(self.watch.items()):
            if now >= watched.until:
                del self.watch[token]
                self.book.remember(token)

    def _heartbeat(self) -> None:
        now = self.clock()
        if now - self._last_heartbeat < HEARTBEAT_SECONDS:
            return
        self._last_heartbeat = now
        status = "actif"
        logger.info(
            "Bot %s — %d paire(s) surveillee(s), %d position(s) ouverte(s), resultat du jour %+.5f BNB",
            status, len(self.watch), len(self.book.positions), self.book.realised_bnb,
        )

    def _save(self) -> None:
        self.book.save(self.book_path)


def _fmt(value: float | None) -> str:
    return "?" if value is None else f"{value:.0f}"
