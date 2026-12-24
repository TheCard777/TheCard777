"""Scam filter, run before every buy. Fail-closed: if a check can't be done,
the token is NOT bought.

1. On-chain simulation (main check): "buy then sell back" is simulated in a
   read-only call (no transaction, no BNB spent) with the real amount. A token
   that can't be sold back, or that takes too much tax, is refused. This works
   on tokens a few seconds old, which public scanners don't know yet.
2. honeypot.is (second opinion): when it knows the token, a bad verdict also
   refuses it. "Unknown token" there is normal for brand-new pairs.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import requests
from web3 import Web3

HONEYPOT_API = "https://api.honeypot.is/v2/IsHoneypot"


@dataclass
class SafetyResult:
    ok: bool
    reason: str
    buy_tax: float | None = None
    sell_tax: float | None = None


def evaluate(data: dict, max_buy_tax: float, max_sell_tax: float) -> SafetyResult:
    """Decide from a honeypot.is answer. Pure function, easy to test."""
    honeypot = (data.get("honeypotResult") or {}).get("isHoneypot")
    simulation = data.get("simulationResult") or {}
    if data.get("simulationSuccess") is False or not simulation:
        return SafetyResult(False, "simulation achat/vente impossible (souvent un piege)")
    if honeypot is not False:
        return SafetyResult(False, "HONEYPOT : on peut acheter mais pas revendre")
    buy_tax = float(simulation.get("buyTax") or 0)
    sell_tax = float(simulation.get("sellTax") or 0)
    if buy_tax > max_buy_tax:
        return SafetyResult(False, f"taxe a l'achat trop haute ({buy_tax:.1f}%)", buy_tax, sell_tax)
    if sell_tax > max_sell_tax:
        return SafetyResult(False, f"taxe a la vente trop haute ({sell_tax:.1f}%)", buy_tax, sell_tax)
    risk = (data.get("summary") or {}).get("riskLevel")
    if isinstance(risk, (int, float)) and risk >= 60:
        return SafetyResult(False, f"risque juge eleve par honeypot.is (niveau {risk})", buy_tax, sell_tax)
    return SafetyResult(True, "ok", buy_tax, sell_tax)


def check_token(token: str, pair: str, max_buy_tax: float, max_sell_tax: float,
                session: requests.Session | None = None) -> SafetyResult:
    http = session or requests
    try:
        response = http.get(
            HONEYPOT_API,
            params={"address": token, "pair": pair, "chainID": 56},
            timeout=15,
        )
        if response.status_code != 200:
            return SafetyResult(False, f"verification anti-arnaque indisponible (HTTP {response.status_code})")
        return evaluate(response.json(), max_buy_tax, max_sell_tax)
    except Exception as error:  # noqa: BLE001 — fail closed
        return SafetyResult(False, f"verification anti-arnaque impossible ({type(error).__name__})")


# --- on-chain simulation ----------------------------------------------------

_SWAPCHECK = json.loads((Path(__file__).with_name("swapcheck.json")).read_text())
_HELPER = Web3.to_checksum_address("0x00000000000000000000000000000000c0ffee01")
_CALLER = Web3.to_checksum_address("0x00000000000000000000000000000000c0ffee02")


def simulate_round_trip(chain, token: str, amount_bnb: float) -> tuple[bool, str, float | None, float | None]:
    """(sell_ok, detail, buy_tax %, sell_tax %) from a simulated buy + sell."""
    w3 = chain.w3
    contract = w3.eth.contract(_HELPER, abi=_SWAPCHECK["abi"])
    data = contract.encode_abi("check", [chain.router.address, chain.wbnb, Web3.to_checksum_address(token)])
    funds = hex(Web3.to_wei(amount_bnb, "ether") * 10 + 10**18)
    try:
        raw = w3.eth.call(
            {"from": _CALLER, "to": _HELPER, "data": data, "value": Web3.to_wei(amount_bnb, "ether"), "gas": 6_000_000},
            "latest",
            {_HELPER: {"code": _SWAPCHECK["runtime"], "balance": funds}, _CALLER: {"balance": funds}},
        )
    except Exception as error:  # noqa: BLE001
        return False, f"achat impossible en simulation ({str(error)[:80]})", None, None
    expected_buy, got_buy, expected_sell, got_sell, sell_ok = w3.codec.decode(["uint256"] * 4 + ["bool"], raw)
    buy_tax = (1 - got_buy / expected_buy) * 100 if expected_buy else None
    sell_tax = (1 - got_sell / expected_sell) * 100 if expected_sell else None
    if got_buy == 0:
        return False, "aucun token recu a l'achat en simulation", buy_tax, None
    if not sell_ok:
        return False, "HONEYPOT : revente impossible en simulation", buy_tax, None
    return True, "ok", buy_tax, sell_tax


def full_check(chain, token: str, pair: str, amount_bnb: float, max_buy_tax: float, max_sell_tax: float,
               session: requests.Session | None = None) -> SafetyResult:
    sell_ok, detail, buy_tax, sell_tax = simulate_round_trip(chain, token, amount_bnb)
    if not sell_ok:
        return SafetyResult(False, detail, buy_tax, sell_tax)
    if buy_tax is not None and buy_tax > max_buy_tax:
        return SafetyResult(False, f"taxe a l'achat trop haute ({buy_tax:.1f}%)", buy_tax, sell_tax)
    if sell_tax is not None and sell_tax > max_sell_tax:
        return SafetyResult(False, f"taxe a la vente trop haute ({sell_tax:.1f}%)", buy_tax, sell_tax)
    second = check_token(token, pair, max_buy_tax, max_sell_tax, session=session)
    if not second.ok and not second.reason.startswith("verification anti-arnaque"):
        return SafetyResult(False, f"{second.reason} (honeypot.is)", buy_tax, sell_tax)
    return SafetyResult(True, "ok", buy_tax, sell_tax)
