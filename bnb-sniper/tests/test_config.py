import pytest

import sniper.config as cfg


def _write(tmp_path, body):
    path = tmp_path / "config.yaml"
    path.write_text(body)
    return path


def test_defaults_demo_mode(tmp_path, monkeypatch):
    monkeypatch.setattr(cfg, "ROOT_DIR", tmp_path)
    config = cfg.load_config(_write(tmp_path, "dry_run: true\n"))
    assert config.dry_run and config.buy_amount_bnb == 0.01


def test_real_mode_needs_a_valid_private_key(tmp_path, monkeypatch):
    monkeypatch.setattr(cfg, "ROOT_DIR", tmp_path)
    monkeypatch.setenv("PRIVATE_KEY", "not-a-key")
    with pytest.raises(ValueError, match="PRIVATE_KEY"):
        cfg.load_config(_write(tmp_path, "dry_run: false\n"))


def test_pasted_key_is_cleaned(tmp_path, monkeypatch):
    monkeypatch.setattr(cfg, "ROOT_DIR", tmp_path)
    monkeypatch.setenv("PRIVATE_KEY", "\x16 0x" + "ab" * 32 + "\u200b\r")
    config = cfg.load_config(_write(tmp_path, "dry_run: false\n"))
    assert config.private_key == "0x" + "ab" * 32


def test_bad_numbers_are_explained(tmp_path, monkeypatch):
    monkeypatch.setattr(cfg, "ROOT_DIR", tmp_path)
    with pytest.raises(ValueError, match="stop_loss_percent"):
        cfg.load_config(_write(tmp_path, "stop_loss_percent: 120\n"))
