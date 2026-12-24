"""License server + client: 1 device per license, unlock after payment."""
import base64
import json

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

from sniper import license as lic

ADMIN = {"X-Admin-Token": "admin-secret"}


def _keypair():
    private = Ed25519PrivateKey.generate()
    raw = private.private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw,
                                serialization.NoEncryption())
    public = private.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return base64.b64encode(raw).decode(), base64.b64encode(public).decode()


@pytest.fixture
def server(tmp_path, monkeypatch):
    private, public = _keypair()
    monkeypatch.setenv("LICENSE_SIGNING_KEY", private)
    monkeypatch.setenv("LICENSE_ADMIN_TOKEN", "admin-secret")
    monkeypatch.setenv("LICENSE_DB", str(tmp_path / "lic.db"))
    from license_server import app as server_app

    with TestClient(server_app.app) as client:
        client.public_key = public
        yield client


class _Session:
    """Routes the bot's requests to the in-process server and records them."""

    def __init__(self, client):
        self.client = client
        self.sent = []

    def post(self, url, json=None, timeout=None):
        self.sent.append(json)
        return self.client.post("/api/v1/activate", json=json)


def _bot(server, key, tmp_path, device="a" * 64, name="cache.json", monkeypatch=None):
    if monkeypatch:
        monkeypatch.setattr(lic, "device_id", lambda: device)
    session = _Session(server)
    client = lic.LicenseClient("http://srv", server.public_key, key, tmp_path / name, session=session)
    return client, session


def _new_key(server):
    return server.post("/api/v1/admin/licenses", json={"customer": "client 1"}, headers=ADMIN).json()["key"]


def test_admin_endpoints_need_token(server):
    assert server.post("/api/v1/admin/licenses", json={}).status_code == 401
    assert server.get("/api/v1/admin/licenses", headers={"X-Admin-Token": "nope"}).status_code == 401


def test_first_device_ok_second_device_blocked_until_unlock(server, tmp_path, monkeypatch):
    key = _new_key(server)
    first, _ = _bot(server, key, tmp_path, "a" * 64, "c1.json", monkeypatch)
    assert first.check().ok
    assert first.check().ok  # same device again: still fine

    second, _ = _bot(server, key, tmp_path, "b" * 64, "c2.json", monkeypatch)
    status = second.check()
    assert not status.ok and status.reason == "device_limit"
    assert "remaining balance" in status.message and "funds are not affected" in status.message

    view = server.get(f"/api/v1/admin/licenses/{key}", headers=ADMIN).json()
    assert len(view["devices"]) == 1 and view["refused_attempts"] == 1

    server.post(f"/api/v1/admin/licenses/{key}/unlock", json={"extra_devices": 1}, headers=ADMIN)
    assert second.check().ok
    third, _ = _bot(server, key, tmp_path, "d" * 64, "c4.json", monkeypatch)
    assert "limited to 2 device(s)" in third.check().message
    monkeypatch.setattr(lic, "device_id", lambda: "a" * 64)
    assert first.check().ok  # first device keeps working


def test_reset_moves_license_to_new_computer(server, tmp_path, monkeypatch):
    key = _new_key(server)
    assert _bot(server, key, tmp_path, "a" * 64, "c1.json", monkeypatch)[0].check().ok
    server.post(f"/api/v1/admin/licenses/{key}/reset", headers=ADMIN)
    assert _bot(server, key, tmp_path, "c" * 64, "c3.json", monkeypatch)[0].check().ok


def test_revoked_and_unknown(server, tmp_path, monkeypatch):
    key = _new_key(server)
    server.post(f"/api/v1/admin/licenses/{key}/revoke", headers=ADMIN)
    assert _bot(server, key, tmp_path, monkeypatch=monkeypatch)[0].check().reason == "revoked"
    assert _bot(server, "AAAAA-BBBBB", tmp_path, monkeypatch=monkeypatch)[0].check().reason == "invalid"


def test_only_key_and_device_fingerprint_are_sent(server, tmp_path, monkeypatch):
    key = _new_key(server)
    client, session = _bot(server, key, tmp_path, monkeypatch=monkeypatch)
    client.check()
    assert set(session.sent[0]) == {"key", "device_id", "device_label", "app_version"}


def test_offline_uses_valid_cache_then_refuses_without(server, tmp_path, monkeypatch):
    key = _new_key(server)
    client, _ = _bot(server, key, tmp_path, monkeypatch=monkeypatch)
    assert client.check().ok

    class Down:
        def post(self, *a, **k):
            raise ConnectionError("server down")

    client.http = Down()
    status = client.check()
    assert status.ok and "cache" in status.message
    (tmp_path / "cache.json").unlink()
    assert client.check().reason == "offline"


def test_fake_server_answer_is_rejected(server, tmp_path, monkeypatch):
    """Someone running their own 'license server' can't unlock the bot."""
    other_private, _ = _keypair()
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey as K

    forger = K.from_private_bytes(base64.b64decode(other_private))
    monkeypatch.setattr(lic, "device_id", lambda: "a" * 64)
    body = base64.b64encode(json.dumps({"key": "X", "device": "a" * 64, "exp": 9e12}).encode()).decode()
    fake = {"status": "ok", "token": body, "signature": base64.b64encode(forger.sign(body.encode())).decode()}

    class FakeServer:
        def post(self, *a, **k):
            class R:
                def json(self_inner):
                    return fake
            return R()

    client = lic.LicenseClient("http://evil", server.public_key, "X", tmp_path / "c.json", session=FakeServer())
    assert client.check().reason == "bad_answer"


def test_not_configured_blocks():
    status = lic.LicenseClient("", "", "KEY", None).check()
    assert not status.ok and status.reason == "not_configured"


def test_device_id_is_stable_hash():
    assert lic.device_id() == lic.device_id() and len(lic.device_id()) == 64


def test_admin_page_served(server):
    page = server.get("/admin")
    assert page.status_code == 200 and "Licences" in page.text
