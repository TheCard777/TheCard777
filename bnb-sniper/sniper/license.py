"""Offline device lock: the bot works only on the computer it was activated for.

No server, no internet needed for the license:
1. The bot shows a device code computed from this computer (e.g. A1B2-C3D4-E5F6-0718).
2. The buyer sends it to the seller, who makes an activation key for that code
   (seller page, with the seller's secret key).
3. The key only matches that device code. On another computer the code is
   different, so the bot stays blocked until the seller makes a key for it
   (once the remaining balance is paid).

The bot only holds the PUBLIC key: it can check a key, never make one.
Nothing is sent anywhere, and the wallet is never involved.
"""
from __future__ import annotations

import base64
import hashlib
import platform
import subprocess
import sys
import uuid
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

MESSAGE_PREFIX = "bnb-sniper-v1:"


def _machine_secret() -> str:
    """A stable identifier of this computer (not personal data)."""
    try:
        if sys.platform == "win32":
            import winreg

            with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography",
                0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY,
            ) as key:
                return winreg.QueryValueEx(key, "MachineGuid")[0]
        if sys.platform == "darwin":
            out = subprocess.run(
                ["ioreg", "-rd1", "-c", "IOPlatformExpertDevice"], capture_output=True, text=True, timeout=5
            ).stdout
            for line in out.splitlines():
                if "IOPlatformUUID" in line:
                    return line.split('"')[-2]
        for path in ("/etc/machine-id", "/var/lib/dbus/machine-id"):
            if Path(path).exists():
                value = Path(path).read_text().strip()
                if value:
                    return value
    except Exception:
        pass
    return f"{uuid.getnode():x}-{platform.node()}"


def device_code() -> str:
    digest = hashlib.sha256(f"bnb-sniper:{_machine_secret()}".encode()).hexdigest()[:16].upper()
    return "-".join(digest[i:i + 4] for i in range(0, 16, 4))


def normalize_key(text: str) -> str:
    return "".join(ch for ch in (text or "") if ch.isalnum() or ch in "+/=-_")


def key_matches(activation_key: str, code: str, public_key_b64: str) -> bool:
    """True if this activation key was made by the seller for this device code."""
    try:
        raw = normalize_key(activation_key).replace("-", "+").replace("_", "/")
        signature = base64.b64decode(raw + "=" * (-len(raw) % 4))
        public = Ed25519PublicKey.from_public_bytes(base64.b64decode(public_key_b64))
        public.verify(signature, (MESSAGE_PREFIX + code).encode())
        return True
    except (InvalidSignature, ValueError, TypeError):
        return False


BLOCKED_MESSAGE = (
    "This bot is not activated on this device.\n"
    "Your license is limited to 1 device. To unlock this one, send this device code\n"
    "to your seller and pay the remaining balance. You will get an activation key.\n"
    "(Your wallet and funds are not affected.)"
)


def ensure_activated(activation_file: Path, public_key_b64: str, ask=input) -> bool:
    """Check the saved key; if missing or for another device, show the device
    code and ask for a key. Returns True when the bot may run."""
    code = device_code()
    if activation_file.exists() and key_matches(activation_file.read_text(), code, public_key_b64):
        return True
    print()
    print("=" * 64)
    print(BLOCKED_MESSAGE)
    print()
    print(f"    DEVICE CODE:  {code}")
    print("=" * 64)
    while True:
        try:
            typed = ask("Paste your activation key (or press Enter to quit): ")
        except EOFError:
            return False
        if not typed.strip():
            return False
        if key_matches(typed, code, public_key_b64):
            activation_file.write_text(normalize_key(typed))
            print("Activated. Thank you!")
            return True
        print("This key does not match this device. Check it, or ask your seller.")
