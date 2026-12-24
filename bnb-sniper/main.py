"""BNB Chain sniper bot — entry point (./start.sh runs this)."""
from __future__ import annotations

import logging
import signal
import sys
from logging.handlers import RotatingFileHandler

from sniper import __version__
from sniper.chain import Chain
from sniper.config import ROOT_DIR, load_config
from sniper.engine import Engine
from sniper.license import LicenseClient
from sniper.license_settings import LICENSE_PUBLIC_KEY, LICENSE_SERVER_URL

logger = logging.getLogger("sniper")


def setup_logging() -> None:
    (ROOT_DIR / "logs").mkdir(exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s", "%Y-%m-%d %H:%M:%S")
    console = logging.StreamHandler(sys.stdout)
    console.setFormatter(fmt)
    file = RotatingFileHandler(ROOT_DIR / "logs" / "sniper.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8")
    file.setFormatter(fmt)
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(console)
    root.addHandler(file)
    for noisy in ("web3", "urllib3"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def main() -> int:
    try:
        config = load_config()
    except FileNotFoundError:
        print("config.yaml introuvable. Lance d'abord : ./install.sh")
        return 1
    except ValueError as error:
        print(f"Probleme de configuration : {error}")
        return 1
    setup_logging()
    logger.info("Sniper BNB Chain version %s", __version__)

    license_client = LicenseClient(
        LICENSE_SERVER_URL, LICENSE_PUBLIC_KEY, config.license_key,
        ROOT_DIR / ".license_cache.json", app_version=__version__,
    )
    status = license_client.check()
    if not status.ok:
        logger.error("LICENCE : %s", status.message)
        if status.reason == "device_limit":
            logger.error("Le bot ne demarre pas sur cet appareil. Ton wallet et tes fonds ne sont pas touches.")
        return 2
    logger.info("Licence OK. %s", status.message if "cache" in status.message else "")

    chain = Chain(config.rpc_url, config.private_key if not config.dry_run else "")
    engine = Engine(config, chain, ROOT_DIR / "positions.json", license_ok=license_client.is_ok)
    try:
        engine.start()
    except Exception as error:  # noqa: BLE001
        logger.error("Connexion a BNB Chain impossible (%s). Verifie internet ou change rpc_url dans config.yaml.", error)
        return 1

    stopping = {"now": False}

    def stop(*_):
        stopping["now"] = True

    signal.signal(signal.SIGINT, stop)
    try:
        signal.signal(signal.SIGTERM, stop)
    except (AttributeError, ValueError):
        pass
    engine.run_forever(should_stop=lambda: stopping["now"])
    logger.info("Bot arrete. Positions ouvertes sauvegardees : %d (reprises au prochain demarrage).",
                len(engine.book.positions))
    return 0


if __name__ == "__main__":
    sys.exit(main())
