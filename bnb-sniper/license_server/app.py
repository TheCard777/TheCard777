"""License server: one license = a limited number of devices (1 by default).

- The first device that starts the bot with a license key is bound to it.
- Another device with the same key is refused with an "unlock" message until
  the seller raises the device limit (after the buyer pays the balance).
- Answers are signed (Ed25519): the bot only trusts a signed "ok", so a fake
  local server can't unlock it.

The server never receives anything but the license key and an anonymous
device fingerprint: no wallet, no private key, no balance.

Environment variables:
  LICENSE_SIGNING_KEY  base64 Ed25519 private key (python -m license_server.keygen)
  LICENSE_ADMIN_TOKEN  long random secret for the /admin endpoints
  LICENSE_DB           sqlite path (default: licenses.db)
  LICENSE_UNLOCK_MESSAGE  optional text shown on a refused device
  LICENSE_TOKEN_HOURS  how long a signed "ok" stays valid offline (default 48)
"""
from __future__ import annotations

import base64
import hmac
import json
import os
import secrets
import sqlite3
import time
from contextlib import asynccontextmanager, closing

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

DEFAULT_UNLOCK_MESSAGE = (
    "This license is already active on another device. It is limited to {max_devices} device(s). "
    "To use the bot on this device too, pay the remaining balance to your seller: "
    "they will unlock your license. Your wallet and funds are not affected."
)


def _db_path() -> str:
    return os.environ.get("LICENSE_DB", "licenses.db")


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(_db_path())
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with closing(_connect()) as conn, conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS licenses (
                key TEXT PRIMARY KEY,
                customer TEXT NOT NULL DEFAULT '',
                max_devices INTEGER NOT NULL DEFAULT 1,
                revoked INTEGER NOT NULL DEFAULT 0,
                created_at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS devices (
                key TEXT NOT NULL,
                device_id TEXT NOT NULL,
                label TEXT NOT NULL DEFAULT '',
                first_seen REAL NOT NULL,
                last_seen REAL NOT NULL,
                PRIMARY KEY (key, device_id)
            );
            CREATE TABLE IF NOT EXISTS refusals (
                key TEXT NOT NULL,
                device_id TEXT NOT NULL,
                label TEXT NOT NULL DEFAULT '',
                at REAL NOT NULL
            );
            """
        )


def _signing_key() -> Ed25519PrivateKey:
    raw = os.environ.get("LICENSE_SIGNING_KEY", "")
    if not raw:
        raise RuntimeError("LICENSE_SIGNING_KEY is not set (run: python -m license_server.keygen)")
    return Ed25519PrivateKey.from_private_bytes(base64.b64decode(raw))


def sign_payload(payload: dict) -> dict:
    body = base64.b64encode(json.dumps(payload, sort_keys=True).encode()).decode()
    signature = base64.b64encode(_signing_key().sign(body.encode())).decode()
    return {"token": body, "signature": signature}


def new_license_key() -> str:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    raw = "".join(secrets.choice(alphabet) for _ in range(20))
    return "-".join(raw[i:i + 5] for i in range(0, 20, 5))


@asynccontextmanager
async def _lifespan(_app):
    init_db()
    _signing_key()  # fail fast if misconfigured
    yield


app = FastAPI(title="Bot license server", docs_url=None, redoc_url=None, lifespan=_lifespan)


class ActivateRequest(BaseModel):
    key: str = Field(min_length=5, max_length=64)
    device_id: str = Field(min_length=16, max_length=128)
    device_label: str = Field(default="", max_length=80)
    app_version: str = Field(default="", max_length=20)


def _refuse(status: str, message: str, code: int) -> JSONResponse:
    return JSONResponse(status_code=code, content={"status": status, "message": message})


@app.post("/api/v1/activate")
def activate(request: ActivateRequest):
    key = request.key.strip().upper()
    now = time.time()
    with closing(_connect()) as conn, conn:
        lic = conn.execute("SELECT * FROM licenses WHERE key = ?", (key,)).fetchone()
        if lic is None:
            return _refuse("invalid", "Unknown license key. Check LICENSE_KEY in your .env file.", 404)
        if lic["revoked"]:
            return _refuse("revoked", "This license has been revoked. Contact your seller.", 403)
        known = conn.execute(
            "SELECT 1 FROM devices WHERE key = ? AND device_id = ?", (key, request.device_id)
        ).fetchone()
        if known:
            conn.execute(
                "UPDATE devices SET last_seen = ?, label = ? WHERE key = ? AND device_id = ?",
                (now, request.device_label, key, request.device_id),
            )
        else:
            used = conn.execute("SELECT COUNT(*) FROM devices WHERE key = ?", (key,)).fetchone()[0]
            if used >= lic["max_devices"]:
                conn.execute(
                    "INSERT INTO refusals (key, device_id, label, at) VALUES (?, ?, ?, ?)",
                    (key, request.device_id, request.device_label, now),
                )
                template = os.environ.get("LICENSE_UNLOCK_MESSAGE") or DEFAULT_UNLOCK_MESSAGE
                message = template.replace("{max_devices}", str(lic["max_devices"]))
                return _refuse("device_limit", message, 403)
            conn.execute(
                "INSERT INTO devices (key, device_id, label, first_seen, last_seen) VALUES (?, ?, ?, ?, ?)",
                (key, request.device_id, request.device_label, now, now),
            )
    hours = float(os.environ.get("LICENSE_TOKEN_HOURS", "48"))
    signed = sign_payload({"key": key, "device": request.device_id, "iat": int(now), "exp": int(now + hours * 3600)})
    return {"status": "ok", **signed}


# --- admin (seller) -----------------------------------------------------------

def require_admin(x_admin_token: str = Header(default="")) -> None:
    expected = os.environ.get("LICENSE_ADMIN_TOKEN", "")
    if not expected or not hmac.compare_digest(x_admin_token, expected):
        raise HTTPException(status_code=401, detail="bad admin token")


class CreateRequest(BaseModel):
    customer: str = Field(default="", max_length=120)
    max_devices: int = Field(default=1, ge=1, le=50)


class UnlockRequest(BaseModel):
    extra_devices: int = Field(default=1, ge=1, le=50)


@app.post("/api/v1/admin/licenses", dependencies=[Depends(require_admin)])
def create_license(request: CreateRequest):
    key = new_license_key()
    with closing(_connect()) as conn, conn:
        conn.execute(
            "INSERT INTO licenses (key, customer, max_devices, created_at) VALUES (?, ?, ?, ?)",
            (key, request.customer, request.max_devices, time.time()),
        )
    return {"key": key, "customer": request.customer, "max_devices": request.max_devices}


def _license_view(conn, key: str) -> dict:
    lic = conn.execute("SELECT * FROM licenses WHERE key = ?", (key,)).fetchone()
    if lic is None:
        raise HTTPException(status_code=404, detail="unknown license")
    devices = conn.execute(
        "SELECT device_id, label, first_seen, last_seen FROM devices WHERE key = ? ORDER BY first_seen", (key,)
    ).fetchall()
    refusals = conn.execute(
        "SELECT COUNT(*) AS n, MAX(at) AS last FROM refusals WHERE key = ?", (key,)
    ).fetchone()
    return {
        "key": key,
        "customer": lic["customer"],
        "max_devices": lic["max_devices"],
        "revoked": bool(lic["revoked"]),
        "devices": [dict(d) for d in devices],
        "refused_attempts": refusals["n"],
        "last_refusal": refusals["last"],
    }


@app.get("/api/v1/admin/licenses", dependencies=[Depends(require_admin)])
def list_licenses():
    with closing(_connect()) as conn:
        keys = [r["key"] for r in conn.execute("SELECT key FROM licenses ORDER BY created_at DESC")]
        return [_license_view(conn, k) for k in keys]


@app.get("/api/v1/admin/licenses/{key}", dependencies=[Depends(require_admin)])
def get_license(key: str):
    with closing(_connect()) as conn:
        return _license_view(conn, key.upper())


@app.post("/api/v1/admin/licenses/{key}/unlock", dependencies=[Depends(require_admin)])
def unlock(key: str, request: UnlockRequest):
    """Balance paid: allow more devices."""
    key = key.upper()
    with closing(_connect()) as conn, conn:
        _license_view(conn, key)
        conn.execute("UPDATE licenses SET max_devices = max_devices + ? WHERE key = ?", (request.extra_devices, key))
        return _license_view(conn, key)


@app.post("/api/v1/admin/licenses/{key}/reset", dependencies=[Depends(require_admin)])
def reset_devices(key: str):
    """Buyer changed computer: forget bound devices (next one to start is bound)."""
    key = key.upper()
    with closing(_connect()) as conn, conn:
        _license_view(conn, key)
        conn.execute("DELETE FROM devices WHERE key = ?", (key,))
        return _license_view(conn, key)


@app.post("/api/v1/admin/licenses/{key}/revoke", dependencies=[Depends(require_admin)])
def revoke(key: str):
    key = key.upper()
    with closing(_connect()) as conn, conn:
        _license_view(conn, key)
        conn.execute("UPDATE licenses SET revoked = 1 WHERE key = ?", (key,))
        return _license_view(conn, key)


@app.get("/admin", include_in_schema=False)
def admin_page():
    """Seller page (works on a phone). The admin token is typed in the page."""
    return FileResponse(os.path.join(os.path.dirname(__file__), "admin.html"))


@app.get("/health")
def health():
    return {"ok": True}
