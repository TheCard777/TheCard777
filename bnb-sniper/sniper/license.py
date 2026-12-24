"""License check: 1 license = a limited number of devices (set by the seller).

Sent to the license server: the license key and an anonymous device
fingerprint (a hash), nothing else. The wallet's private key never leaves
this computer.

The server's "ok" is signed. It is cached so a short server outage does not
stop the bot: the cached "ok" stays valid for its lifetime (48 h by default).
"""
from __future__ import annotations

import base64
import hashlib
import json
import platform
import subprocess
import sys
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

import requests
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

RECHECK_SECONDS = 6 * 3600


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


def device_id() -> str:
    return hashlib.sha256(f"bnb-sniper:{_machine_secret()}".encode()).hexdigest()


def device_label() -> str:
    return f"{platform.system()} {platform.release()}"[:80]


@dataclass
class LicenseStatus:
    ok: bool
    reason: str           # ok | device_limit | revoked | invalid | offline | not_configured | bad_answer
    message: str


def verify_token(token: str, signature: str, public_key_b64: str, key: str, device: str,
                 now: float | None = None) -> bool:
    try:
        public = Ed25519PublicKey.from_public_bytes(base64.b64decode(public_key_b64))
        public.verify(base64.b64decode(signature), token.encode())
        payload = json.loads(base64.b64decode(token))
    except (InvalidSignature, ValueError, TypeError):
        return False
    now = time.time() if now is None else now
    return payload.get("key") == key.strip().upper() and payload.get("device") == device and payload.get("exp", 0) > now


class LicenseClient:
    def __init__(self, server_url: str, public_key: str, license_key: str, cache_path: Path,
                 app_version: str = "", session=None):
        self.server_url = server_url.rstrip("/")
        self.public_key = public_key
        self.license_key = license_key.strip().upper()
        self.cache_path = cache_path
        self.app_version = app_version
        self.http = session or requests
        self.device = device_id()
        self.status = LicenseStatus(False, "not_checked", "")
        self._checked_at = 0.0

    def _cached_ok(self) -> bool:
        try:
            data = json.loads(self.cache_path.read_text())
            return verify_token(data["token"], data["signature"], self.public_key, self.license_key, self.device)
        except Exception:
            return False

    def check(self) -> LicenseStatus:
        self._checked_at = time.time()
        if not self.server_url or not self.public_key:
            self.status = LicenseStatus(False, "not_configured", "Licence non configuree par le vendeur.")
            return self.status
        if not self.license_key:
            self.status = LicenseStatus(False, "invalid", "LICENSE_KEY manquante dans .env (donnee par ton vendeur).")
            return self.status
        try:
            response = self.http.post(
                f"{self.server_url}/api/v1/activate",
                json={"key": self.license_key, "device_id": self.device,
                      "device_label": device_label(), "app_version": self.app_version},
                timeout=20,
            )
            data = response.json()
        except Exception:
            if self._cached_ok():
                self.status = LicenseStatus(True, "ok", "Serveur de licence injoignable : licence en cache encore valide.")
            else:
                self.status = LicenseStatus(False, "offline", "Serveur de licence injoignable et pas de licence en cache valide.")
            return self.status
        if data.get("status") == "ok":
            if verify_token(data.get("token", ""), data.get("signature", ""), self.public_key,
                            self.license_key, self.device):
                self.cache_path.write_text(json.dumps({"token": data["token"], "signature": data["signature"]}))
                self.status = LicenseStatus(True, "ok", "Licence valide.")
            else:
                self.status = LicenseStatus(False, "bad_answer", "Reponse du serveur de licence non authentique.")
            return self.status
        reason = str(data.get("status") or "invalid")
        if reason in ("device_limit", "revoked", "invalid"):
            try:
                self.cache_path.unlink()
            except FileNotFoundError:
                pass
        self.status = LicenseStatus(False, reason, str(data.get("message") or "Licence refusee."))
        return self.status

    def is_ok(self) -> bool:
        """For the engine: re-checks every few hours, otherwise answers from memory."""
        if time.time() - self._checked_at >= RECHECK_SECONDS:
            self.check()
        return self.status.ok
