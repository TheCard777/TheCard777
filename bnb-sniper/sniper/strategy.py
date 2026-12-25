"""Pure decision logic (no network): watchlist, entries, exits, daily limit."""
from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path


@dataclass
class Position:
    token: str
    pair: str
    symbol: str
    decimals: int
    amount: int            # raw token units held
    cost_bnb: float        # BNB spent
    opened_at: float
    paper: bool
    buy_tx: str = ""
    sell_tax: float = 0.0  # % taken by the token on sale (from the safety check)
    sell_failures: int = 0
    peak_pnl: float = 0.0  # best result seen so far, in % (for the trailing stop)

    def pnl_percent(self, value_bnb: float) -> float:
        return (value_bnb / self.cost_bnb - 1) * 100 if self.cost_bnb > 0 else 0.0


def exit_reason(position: Position, value_bnb: float, now: float, take_profit: float,
                stop_loss: float, max_hold_minutes: float, trailing_activate: float = 0.0,
                trailing_distance: float = 0.0) -> str | None:
    """Why this position must be sold now, or None to keep holding.

    Trailing stop (auto threshold): once the position has been up by
    `trailing_activate` %, the exit level follows the best price seen and
    sells if the price falls `trailing_distance` % below that best price.
    take_profit 0 = no fixed take profit (the trailing stop handles gains).
    """
    pnl = position.pnl_percent(value_bnb)
    if pnl <= -stop_loss:
        return f"stop loss ({pnl:+.1f}%)"
    if trailing_distance and position.peak_pnl >= trailing_activate:
        floor = ((1 + position.peak_pnl / 100) * (1 - trailing_distance / 100) - 1) * 100
        if pnl <= floor:
            return f"stop suiveur ({pnl:+.1f}%, meilleur {position.peak_pnl:+.1f}%)"
    if take_profit and pnl >= take_profit:
        return f"prise de profit ({pnl:+.1f}%)"
    if now - position.opened_at >= max_hold_minutes * 60:
        return f"duree max atteinte ({pnl:+.1f}%)"
    return None


def liquidity_verdict(liquidity_bnb: float, min_bnb: float, max_bnb: float) -> str | None:
    """None if the pool size is acceptable, else why not (yet)."""
    if liquidity_bnb < min_bnb:
        return f"liquidite trop faible ({liquidity_bnb:.2f} BNB < {min_bnb:g})"
    if max_bnb and liquidity_bnb > max_bnb:
        return f"liquidite trop grosse ({liquidity_bnb:.2f} BNB > {max_bnb:g})"
    return None


def _today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


@dataclass
class Book:
    """Open positions + today's realised result, saved to disk so a restart
    keeps managing (and selling) what was bought."""
    positions: dict[str, Position] = field(default_factory=dict)
    day: str = field(default_factory=_today)
    realised_bnb: float = 0.0
    seen_tokens: list[str] = field(default_factory=list)

    def record_close(self, pnl_bnb: float) -> None:
        if self.day != _today():
            self.day, self.realised_bnb = _today(), 0.0
        self.realised_bnb += pnl_bnb

    def daily_loss_reached(self, limit_bnb: float) -> bool:
        if self.day != _today():
            self.day, self.realised_bnb = _today(), 0.0
        return bool(limit_bnb) and self.realised_bnb <= -limit_bnb

    def remember(self, token: str, keep: int = 5000) -> None:
        if token not in self.seen_tokens:
            self.seen_tokens.append(token)
            del self.seen_tokens[:-keep]

    def save(self, path: Path) -> None:
        data = {
            "positions": {k: asdict(v) for k, v in self.positions.items()},
            "day": self.day,
            "realised_bnb": self.realised_bnb,
            "seen_tokens": self.seen_tokens,
        }
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=1))
        tmp.replace(path)

    @classmethod
    def load(cls, path: Path) -> "Book":
        if not path.exists():
            return cls()
        data = json.loads(path.read_text())
        return cls(
            positions={k: Position(**v) for k, v in data.get("positions", {}).items()},
            day=data.get("day", _today()),
            realised_bnb=float(data.get("realised_bnb", 0.0)),
            seen_tokens=list(data.get("seen_tokens", [])),
        )


def now() -> float:
    return time.time()
