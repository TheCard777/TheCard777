import sniper.safety as safety
from sniper.safety import check_token, evaluate

GOOD = {"honeypotResult": {"isHoneypot": False}, "simulationSuccess": True,
        "simulationResult": {"buyTax": 2, "sellTax": 3}, "summary": {"riskLevel": 1}}


def test_good_token():
    result = evaluate(GOOD, 10, 10)
    assert result.ok and result.sell_tax == 3


def test_honeypot_refused():
    data = dict(GOOD, honeypotResult={"isHoneypot": True})
    assert "HONEYPOT" in evaluate(data, 10, 10).reason


def test_failed_simulation_refused():
    assert not evaluate({"simulationSuccess": False}, 10, 10).ok


def test_high_sell_tax_refused():
    data = dict(GOOD, simulationResult={"buyTax": 0, "sellTax": 35})
    assert "vente" in evaluate(data, 10, 10).reason


def test_high_risk_refused():
    assert not evaluate(dict(GOOD, summary={"riskLevel": 90}), 10, 10).ok


def test_api_down_fails_closed():
    class Down:
        def get(self, *a, **k):
            raise ConnectionError("down")
    result = check_token("0xT", "0xP", 10, 10, session=Down())
    assert not result.ok and "impossible" in result.reason


class _NotFound:
    def get(self, *a, **k):
        class R:
            status_code = 404
        return R()


def _sim(monkeypatch, result):
    monkeypatch.setattr(safety, "simulate_round_trip", lambda chain, token, amount: result)


def test_full_check_new_token_unknown_to_scanner_is_judged_by_simulation(monkeypatch):
    _sim(monkeypatch, (True, "ok", 1.0, 2.0))
    result = safety.full_check(None, "0xT", "0xP", 0.01, 10, 10, session=_NotFound())
    assert result.ok and result.sell_tax == 2.0


def test_full_check_simulated_honeypot_refused(monkeypatch):
    _sim(monkeypatch, (False, "HONEYPOT : revente impossible en simulation", 0.0, None))
    assert "HONEYPOT" in safety.full_check(None, "0xT", "0xP", 0.01, 10, 10, session=_NotFound()).reason


def test_full_check_simulated_tax_too_high(monkeypatch):
    _sim(monkeypatch, (True, "ok", 0.0, 40.0))
    assert "vente" in safety.full_check(None, "0xT", "0xP", 0.01, 10, 10, session=_NotFound()).reason


def test_full_check_scanner_veto(monkeypatch):
    _sim(monkeypatch, (True, "ok", 0.0, 0.0))

    class Bad:
        def get(self, *a, **k):
            class R:
                status_code = 200

                def json(self_inner):
                    return {"honeypotResult": {"isHoneypot": True}, "simulationSuccess": True,
                            "simulationResult": {"buyTax": 0, "sellTax": 0}}
            return R()

    result = safety.full_check(None, "0xT", "0xP", 0.01, 10, 10, session=Bad())
    assert not result.ok and "honeypot.is" in result.reason
