from sniper.strategy import Book, Position, exit_reason, liquidity_verdict


def _pos(cost=0.01, opened=0.0):
    return Position("0xT", "0xP", "TKN", 18, 1000, cost, opened, True)


def test_take_profit():
    assert "prise de profit" in exit_reason(_pos(), 0.015, 10, 50, 25, 60)


def test_stop_loss():
    assert "stop loss" in exit_reason(_pos(), 0.0074, 10, 50, 25, 60)


def test_max_duration():
    assert "duree max" in exit_reason(_pos(), 0.0101, 3601, 50, 25, 60)


def test_hold():
    assert exit_reason(_pos(), 0.011, 10, 50, 25, 60) is None


def test_liquidity():
    assert liquidity_verdict(4.9, 5, 0)
    assert liquidity_verdict(5, 5, 0) is None
    assert liquidity_verdict(600, 5, 500)


def test_book_roundtrip_and_daily_loss(tmp_path):
    book = Book()
    book.positions["0xT"] = _pos()
    book.record_close(-0.03)
    book.record_close(-0.03)
    book.remember("0xA")
    path = tmp_path / "positions.json"
    book.save(path)
    again = Book.load(path)
    assert again.positions["0xT"].cost_bnb == 0.01
    assert again.seen_tokens == ["0xA"]
    assert again.daily_loss_reached(0.05)
    assert not again.daily_loss_reached(0)  # 0 = no limit
