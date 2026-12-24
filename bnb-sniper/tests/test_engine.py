"""Engine scenarios with a fake blockchain (no network)."""
from sniper.chain import NewPair, TxResult
from sniper.config import Config
from sniper.engine import MAX_SELL_ATTEMPTS, Engine
from sniper.safety import SafetyResult


def _config(**over):
    base = dict(
        dry_run=True, rpc_url="x", buy_amount_bnb=0.01, max_open_positions=2, min_liquidity_bnb=5,
        max_liquidity_bnb=0, watch_window_minutes=10, max_buy_tax_percent=10, max_sell_tax_percent=10,
        take_profit_percent=50, stop_loss_percent=25, max_hold_minutes=60, slippage_percent=15,
        daily_loss_limit_bnb=0.05, poll_seconds=2,
    )
    base.update(over)
    return Config(**base)


class FakeChain:
    def __init__(self):
        self.pairs = [None] * 100       # 100 pre-existing pairs (never bought)
        self.liquidity = {}
        self.price = {}                 # token -> BNB value of 1000 units
        self.bnb = 1.0
        self.sell_ok = True
        self.buys, self.sells = [], []
        self.address = "0xME"
        self.w3 = type("W3", (), {"eth": type("Eth", (), {"gas_price": 0})()})()

    def connect(self):
        return 1

    def pair_count(self):
        return len(self.pairs)

    def add_pair(self, token):
        self.pairs.append(token)

    def new_pair(self, index):
        token = self.pairs[index]
        return None if token is None else NewPair(index, "0xPAIR" + token, token, True, 0)

    def bnb_liquidity(self, pair):
        return self.liquidity.get(pair.token, 0.0)

    def token_meta(self, token):
        return token.upper(), 18

    def quote_buy(self, token, bnb):
        return 1000

    def quote_sell(self, token, amount):
        return self.price[token] * amount / 1000

    def token_balance(self, token):
        return 1000 if token in self.buys else 0

    def bnb_balance(self):
        return self.bnb

    def buy(self, token, bnb, slippage):
        self.buys.append(token)
        self.bnb -= bnb
        return TxResult(True, "0xbuy")

    def sell(self, token, amount, slippage):
        if not self.sell_ok:
            return TxResult(False, "0xfail", "revert")
        self.sells.append(token)
        self.bnb += self.quote_sell(token, amount)
        return TxResult(True, "0xsell")


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def _safe(*a):
    return SafetyResult(True, "ok", 0, 0)


def _engine(tmp_path, chain, clock, config=None, license_ok=lambda: True, safety_check=_safe):
    engine = Engine(config or _config(), chain, tmp_path / "positions.json", license_ok=license_ok,
                    safety_check=safety_check, clock=clock)
    engine.start()
    return engine


def test_old_pairs_are_never_bought(tmp_path):
    chain = FakeChain()
    engine = _engine(tmp_path, chain, Clock())
    engine.tick()
    assert engine.watch == {} and engine.next_index == 100


def test_waits_for_liquidity_then_buys_and_takes_profit(tmp_path):
    chain, clock = FakeChain(), Clock()
    engine = _engine(tmp_path, chain, clock)
    chain.add_pair("tok")
    engine.tick()
    assert "tok" in engine.watch and not engine.book.positions   # no liquidity yet
    chain.liquidity["tok"] = 8
    chain.price["tok"] = 0.01
    engine.tick()
    assert "tok" in engine.book.positions and engine.book.positions["tok"].paper
    chain.price["tok"] = 0.016  # +60 %
    clock.t += 5
    engine.tick()
    assert not engine.book.positions
    assert round(engine.book.realised_bnb, 6) == 0.006


def test_scam_token_is_skipped_and_never_retried(tmp_path):
    chain = FakeChain()
    engine = _engine(tmp_path, chain, Clock(), safety_check=lambda *a: SafetyResult(False, "HONEYPOT"))
    chain.add_pair("scam")
    chain.liquidity["scam"] = 10
    engine.tick()
    engine.tick()
    assert not engine.book.positions and "scam" in engine.book.seen_tokens and "scam" not in engine.watch


def test_pair_without_liquidity_expires(tmp_path):
    chain, clock = FakeChain(), Clock()
    engine = _engine(tmp_path, chain, clock)
    chain.add_pair("dead")
    engine.tick()
    clock.t += 11 * 60
    engine.tick()
    assert "dead" not in engine.watch


def test_license_blocked_stops_buys_but_keeps_selling(tmp_path):
    chain, clock = FakeChain(), Clock()
    allowed = {"ok": True}
    engine = _engine(tmp_path, chain, clock, license_ok=lambda: allowed["ok"])
    chain.add_pair("a")
    chain.liquidity["a"] = 9
    chain.price["a"] = 0.01
    engine.tick()
    assert "a" in engine.book.positions
    allowed["ok"] = False
    chain.add_pair("b")
    chain.liquidity["b"] = 9
    chain.price["b"] = 0.01
    chain.price["a"] = 0.007  # -30 % -> stop loss must still happen
    engine.tick()
    assert "b" not in engine.book.positions
    assert "a" not in engine.book.positions


def test_max_open_positions(tmp_path):
    chain = FakeChain()
    engine = _engine(tmp_path, chain, Clock())
    for t in ("a", "b", "c"):
        chain.add_pair(t)
        chain.liquidity[t] = 9
        chain.price[t] = 0.01
    engine.tick()
    assert len(engine.book.positions) == 2


def test_daily_loss_limit_stops_buying(tmp_path):
    chain, clock = FakeChain(), Clock()
    engine = _engine(tmp_path, chain, clock, config=_config(daily_loss_limit_bnb=0.005, max_open_positions=1))
    chain.add_pair("a")
    chain.liquidity["a"] = 9
    chain.price["a"] = 0.01
    engine.tick()
    chain.price["a"] = 0.004
    engine.tick()                      # stop loss: -0.006 BNB
    chain.add_pair("b")
    chain.liquidity["b"] = 9
    chain.price["b"] = 0.01
    engine.tick()
    assert not engine.book.positions


def test_real_mode_unsellable_token_is_abandoned(tmp_path):
    chain, clock = FakeChain(), Clock()
    engine = _engine(tmp_path, chain, clock, config=_config(dry_run=False))
    chain.add_pair("rug")
    chain.liquidity["rug"] = 9
    chain.price["rug"] = 0.01
    engine.tick()
    assert chain.buys == ["rug"]
    chain.price["rug"] = 0.001
    chain.sell_ok = False
    for _ in range(MAX_SELL_ATTEMPTS):
        engine.tick()
    assert not engine.book.positions


def test_positions_survive_restart(tmp_path):
    chain, clock = FakeChain(), Clock()
    engine = _engine(tmp_path, chain, clock)
    chain.add_pair("a")
    chain.liquidity["a"] = 9
    chain.price["a"] = 0.01
    engine.tick()
    again = _engine(tmp_path, chain, clock)
    assert "a" in again.book.positions


def test_not_enough_bnb_no_buy(tmp_path):
    chain = FakeChain()
    chain.bnb = 0.005
    engine = _engine(tmp_path, chain, Clock(), config=_config(dry_run=False))
    chain.add_pair("a")
    chain.liquidity["a"] = 9
    chain.price["a"] = 0.01
    engine.tick()
    assert not chain.buys
