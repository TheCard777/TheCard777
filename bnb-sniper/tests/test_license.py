"""Offline 1-device activation."""
import base64

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from sniper import license as lic


def _seller():
    private = Ed25519PrivateKey.generate()
    public = private.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return private, base64.b64encode(public).decode()


def _key_for(private, code):
    sig = private.sign((lic.MESSAGE_PREFIX + code).encode())
    return base64.urlsafe_b64encode(sig).decode().rstrip("=")


def test_device_code_format_and_stable():
    code = lic.device_code()
    assert code == lic.device_code() and len(code) == 19 and code.count("-") == 3


def test_key_works_only_for_its_device():
    private, public = _seller()
    key = _key_for(private, "AAAA-BBBB-CCCC-DDDD")
    assert lic.key_matches(key, "AAAA-BBBB-CCCC-DDDD", public)
    assert not lic.key_matches(key, "AAAA-BBBB-CCCC-DDDE", public)


def test_key_from_someone_else_is_refused():
    real_private, public = _seller()
    other_private, _ = _seller()
    assert not lic.key_matches(_key_for(other_private, "AAAA-BBBB-CCCC-DDDD"), "AAAA-BBBB-CCCC-DDDD", public)


def test_pasted_key_with_spaces_and_newline_still_works():
    private, public = _seller()
    key = _key_for(private, "AAAA-BBBB-CCCC-DDDD")
    assert lic.key_matches(f"  {key[:40]} {key[40:]}\r\n", "AAAA-BBBB-CCCC-DDDD", public)


def test_first_start_asks_key_then_remembers(tmp_path, monkeypatch, capsys):
    private, public = _seller()
    monkeypatch.setattr(lic, "device_code", lambda: "AAAA-BBBB-CCCC-DDDD")
    answers = iter(["wrong-key", _key_for(private, "AAAA-BBBB-CCCC-DDDD")])
    assert lic.ensure_activated(tmp_path / "activation.txt", public, ask=lambda p: next(answers))
    out = capsys.readouterr().out
    assert "DEVICE CODE:  AAAA-BBBB-CCCC-DDDD" in out and "does not match" in out
    assert lic.ensure_activated(tmp_path / "activation.txt", public, ask=lambda p: "")  # no question now


def test_copied_folder_on_another_computer_is_blocked(tmp_path, monkeypatch, capsys):
    private, public = _seller()
    (tmp_path / "activation.txt").write_text(_key_for(private, "AAAA-BBBB-CCCC-DDDD"))
    monkeypatch.setattr(lic, "device_code", lambda: "EEEE-FFFF-0000-1111")
    assert not lic.ensure_activated(tmp_path / "activation.txt", public, ask=lambda p: "")
    assert "remaining balance" in capsys.readouterr().out
