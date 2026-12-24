"""Setup: asks the license key (and, for real mode, the bot wallet's private
key) and writes .env. English on screen: the buyer reads it."""
from __future__ import annotations

import getpass
import re
import shutil
import subprocess
import sys
from pathlib import Path

from sniper.config import clean_secret

ROOT = Path(__file__).resolve().parent
PRIVATE_KEY_RE = re.compile(r"^(0x)?[0-9a-fA-F]{64}$")
CTRL_V = "\x16"


def read_clipboard() -> str:
    """Ctrl+V in the Git Bash window types \\x16 instead of pasting: read the
    clipboard ourselves in that case."""
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes

            user32, kernel32 = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32")
            user32.GetClipboardData.restype = wintypes.HANDLE
            kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
            kernel32.GlobalLock.restype = wintypes.LPVOID
            kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
            if user32.OpenClipboard(None):
                try:
                    handle = user32.GetClipboardData(13)
                    pointer = kernel32.GlobalLock(handle) if handle else None
                    if pointer:
                        try:
                            return ctypes.wstring_at(pointer)
                        finally:
                            kernel32.GlobalUnlock(handle)
                finally:
                    user32.CloseClipboard()
        except Exception:
            pass
        commands = [["powershell", "-NoProfile", "-Command", "Get-Clipboard -Raw"]]
    elif sys.platform == "darwin":
        commands = [["pbpaste"]]
    else:
        commands = [["wl-paste", "-n"], ["xclip", "-o", "-selection", "clipboard"]]
    for command in commands:
        if shutil.which(command[0]):
            try:
                out = subprocess.run(command, capture_output=True, text=True, timeout=5)
                if out.returncode == 0 and out.stdout:
                    return out.stdout
            except Exception:
                pass
    return ""


def ask(prompt: str, secret: bool = False) -> str:
    try:
        raw = getpass.getpass(prompt) if secret and sys.stdin.isatty() else input(prompt)
    except EOFError:
        return ""
    if CTRL_V in raw:
        raw = raw.replace(CTRL_V, read_clipboard())
    return clean_secret(raw)


def main() -> None:
    print("=" * 60)
    print("  BNB Chain sniper bot - setup")
    print("=" * 60)
    env = ROOT / ".env"
    if env.exists() and input("A configuration already exists. Replace it? (y/n) [n] ").strip().lower() not in ("y", "yes", "o", "oui"):
        print("Configuration kept.")
        return
    print("\nPaste with right click, Shift+Insert or Ctrl+V.")
    license_key = ""
    while not license_key:
        license_key = ask("License key (from your seller): ").upper()
    print(f"  -> received ({len(license_key)} characters)")

    print("\nPrivate key of a wallet DEDICATED to the bot (never your main wallet).")
    print("Only needed for real trading. It never leaves this computer.")
    print("Press Enter to skip (demo mode only).")
    private_key = ""
    while True:
        private_key = ask("Private key (hidden): ", secret=True)
        if not private_key or PRIVATE_KEY_RE.match(private_key):
            break
        print("  !! That is not a private key (64 hexadecimal characters). Try again or press Enter.")
    if private_key:
        print(f"  -> received ({len(private_key)} characters)")
    env.write_text(f"LICENSE_KEY={license_key}\nPRIVATE_KEY={private_key}\n", encoding="utf-8")
    print("\nSaved. The bot starts in DEMO mode (dry_run: true in config.yaml).")
    print("Start it with: ./start.sh")


if __name__ == "__main__":
    main()
