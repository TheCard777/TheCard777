"""Loads config.yaml and .env into one Config object, with plain-language errors."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

import yaml
from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parent.parent

_PRIVATE_KEY_RE = re.compile(r"^(0x)?[0-9a-fA-F]{64}$")


@dataclass
class Config:
    dry_run: bool
    rpc_url: str
    buy_amount_bnb: float
    max_open_positions: int
    min_liquidity_bnb: float
    max_liquidity_bnb: float
    watch_window_minutes: float
    max_buy_tax_percent: float
    max_sell_tax_percent: float
    take_profit_percent: float
    stop_loss_percent: float
    max_hold_minutes: float
    slippage_percent: float
    daily_loss_limit_bnb: float
    poll_seconds: float
    private_key: str = ""
    trailing_activate_percent: float = 20.0
    trailing_distance_percent: float = 15.0


def _number(raw: dict, key: str, default: float, *, minimum: float = 0.0, allow_zero: bool = True) -> float:
    value = raw.get(key, default)
    try:
        value = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"'{key}' doit etre un nombre dans config.yaml (valeur lue : {value!r}).") from None
    if value < minimum or (not allow_zero and value == 0):
        raise ValueError(f"'{key}' a une valeur invalide dans config.yaml : {value}.")
    return value


def clean_secret(value: str | None) -> str:
    """Strip spaces and invisible characters that copy-paste adds."""
    value = re.sub("[\u200b\u200c\u200d\u2060\ufeff]", "", value or "")
    return re.sub(r"[\x00-\x1f\x7f]", "", value).strip()


def load_config(config_path: str | Path = ROOT_DIR / "config.yaml") -> Config:
    load_dotenv(ROOT_DIR / ".env", interpolate=False)
    try:
        with open(config_path, encoding="utf-8") as f:
            raw = yaml.safe_load(f) or {}
    except yaml.YAMLError as e:
        raise ValueError(f"config.yaml est mal forme : {e}") from None
    if not isinstance(raw, dict):
        raise ValueError("config.yaml est vide ou invalide.")

    config = Config(
        dry_run=bool(raw.get("dry_run", True)),
        rpc_url=str(raw.get("rpc_url") or "https://bsc-dataseed.bnbchain.org").strip(),
        buy_amount_bnb=_number(raw, "buy_amount_bnb", 0.01, allow_zero=False),
        max_open_positions=int(_number(raw, "max_open_positions", 3, minimum=1)),
        min_liquidity_bnb=_number(raw, "min_liquidity_bnb", 5),
        max_liquidity_bnb=_number(raw, "max_liquidity_bnb", 0),
        watch_window_minutes=_number(raw, "watch_window_minutes", 10, allow_zero=False),
        max_buy_tax_percent=_number(raw, "max_buy_tax_percent", 10),
        max_sell_tax_percent=_number(raw, "max_sell_tax_percent", 10),
        take_profit_percent=_number(raw, "take_profit_percent", 0),
        trailing_activate_percent=_number(raw, "trailing_activate_percent", 20),
        trailing_distance_percent=_number(raw, "trailing_distance_percent", 15),
        stop_loss_percent=_number(raw, "stop_loss_percent", 25, allow_zero=False),
        max_hold_minutes=_number(raw, "max_hold_minutes", 60, allow_zero=False),
        slippage_percent=_number(raw, "slippage_percent", 15, allow_zero=False),
        daily_loss_limit_bnb=_number(raw, "daily_loss_limit_bnb", 0.05),
        poll_seconds=_number(raw, "poll_seconds", 2, allow_zero=False),
        private_key=clean_secret(os.getenv("PRIVATE_KEY")),
    )
    if config.stop_loss_percent >= 100:
        raise ValueError("'stop_loss_percent' doit etre inferieur a 100.")
    if config.trailing_distance_percent >= 100:
        raise ValueError("'trailing_distance_percent' doit etre inferieur a 100.")
    if not config.take_profit_percent and not config.trailing_distance_percent:
        raise ValueError("Mets au moins take_profit_percent ou trailing_distance_percent (sinon le bot ne prend jamais ses gains).")
    if config.slippage_percent >= 50:
        raise ValueError("'slippage_percent' est beaucoup trop haut (max 49).")
    if not config.dry_run and not _PRIVATE_KEY_RE.match(config.private_key):
        raise ValueError(
            "Mode reel : PRIVATE_KEY manquante ou invalide dans .env (64 caracteres "
            "hexadecimaux, avec ou sans 0x). Relance install.bat."
        )
    return config
