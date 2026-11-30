"""Asking a person. The answer has to come from someone at the screen, not from the agent.

Methods (setting "approval" in config.json):
  auto    macOS dialog, or zenity/kdialog on a Linux desktop
  dialog  same as auto, but never falls back
  tty     a prompt on the controlling terminal; the person types a code shown there
  never   nothing can be approved
"""

from __future__ import annotations

import os
import random
import shutil
import subprocess
import sys
from typing import Callable

TIMEOUT = 300


def _macos(title: str, body: str) -> bool | None:
    script = [
        "-e", "on run argv",
        "-e", 'display dialog (item 2 of argv) buttons {"Deny", "Allow"} default button "Deny" '
        f"with title (item 1 of argv) with icon caution giving up after {TIMEOUT}",
        "-e", "end run",
    ]  # fmt: skip
    try:
        r = subprocess.run(["osascript", *script, title, body], capture_output=True, text=True, timeout=TIMEOUT + 20)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return "button returned:Allow" in r.stdout


def _linux(title: str, body: str) -> bool | None:
    if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        return None
    if shutil.which("zenity"):
        cmd = ["zenity", "--question", "--title", title, "--text", body, "--ok-label=Allow", "--cancel-label=Deny",
               "--default-cancel", f"--timeout={TIMEOUT}"]  # fmt: skip
    elif shutil.which("kdialog"):
        cmd = ["kdialog", "--title", title, "--warningyesno", body, "--yes-label", "Allow", "--no-label", "Deny"]
    else:
        return None
    try:
        return subprocess.run(cmd, capture_output=True, timeout=TIMEOUT + 20).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _tty(title: str, body: str) -> bool | None:
    """Read from the controlling terminal. The code makes a piped "yes" useless."""
    try:
        tty = open("/dev/tty", "r+")
    except OSError:
        return None
    code = f"{random.SystemRandom().randrange(1000, 10000)}"
    with tty:
        tty.write(f"\n== {title} ==\n{body}\n\nType {code} to allow, anything else to deny: ")
        tty.flush()
        return tty.readline().strip() == code


def dialog(title: str, body: str) -> bool | None:
    """True/False from a desktop dialog, or None when no dialog is available here."""
    if sys.platform == "darwin" and shutil.which("osascript"):
        return _macos(title, body)
    if sys.platform.startswith("linux"):
        return _linux(title, body)
    return None


def ask(title: str, body: str, method: str = "auto") -> bool:
    """Ask a person. Anything but an explicit yes is a no."""
    chain: list = {
        "auto": [dialog],
        "dialog": [dialog],
        "tty": [_tty],
        "never": [],
    }.get(method, [dialog])
    for fn in chain:
        answer = fn(title, body)
        if answer is not None:
            return answer
    sys.stderr.write(
        "commit-warden: no way to ask a person here (no desktop dialog). "
        'Set "approval": "tty" in the settings if you work in a terminal.\n'
    )
    return False


Asker = Callable[[str, str, str], bool]
