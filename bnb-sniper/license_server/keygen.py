"""Generate the license signing key pair and an admin token.

    python -m license_server.keygen

- LICENSE_SIGNING_KEY and LICENSE_ADMIN_TOKEN go in the SERVER's environment
  (never in the bot, never shared).
- The PUBLIC key goes in the bot: sniper/license_settings.py.
"""
import base64
import secrets

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey


def main() -> None:
    private = Ed25519PrivateKey.generate()
    private_raw = private.private_bytes(
        serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption()
    )
    public_raw = private.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    print("# --- SERVEUR (variables d'environnement, a garder secretes) ---")
    print(f"LICENSE_SIGNING_KEY={base64.b64encode(private_raw).decode()}")
    print(f"LICENSE_ADMIN_TOKEN={secrets.token_urlsafe(32)}")
    print()
    print("# --- BOT (sniper/license_settings.py) ---")
    print(f'LICENSE_PUBLIC_KEY = "{base64.b64encode(public_raw).decode()}"')


if __name__ == "__main__":
    main()
