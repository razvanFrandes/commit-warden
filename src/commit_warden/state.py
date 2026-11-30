"""State and settings, kept outside every project so a commit cannot loosen them.

Layout under the warden home (WARDEN_HOME, default ~/.commit-warden):
  config.json            defaults for every repository
  log.jsonl              one line per event, read by `stats`
  <repo-key>/config.json settings for one repository
  <repo-key>/...         attempts, pending approval, approvals, passed trees
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from typing import Any, Dict

from .gitrepo import Repo

MARK = "# commit-warden"  # identifies our line in a pre-commit hook
DEFAULTS: Dict[str, Any] = {"checks": "auto", "maxAttempts": 3, "timeoutSeconds": 900, "approval": "auto"}


def home() -> str:
    return os.path.realpath(os.environ.get("WARDEN_HOME") or os.path.expanduser("~/.commit-warden"))


def read_json(path: str, default: Any) -> Any:
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def write_json(path: str, data: Any) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w") as f:
        json.dump(data, f, indent=1)
    os.replace(tmp, path)


def log(event: Dict[str, Any]) -> None:
    os.makedirs(home(), exist_ok=True)
    with open(os.path.join(home(), "log.jsonl"), "a") as f:
        f.write(json.dumps({**event, "at": int(time.time())}) + "\n")


class Store:
    """Per-repository state. Worktrees of one repository share it."""

    def __init__(self, repo: Repo):
        self.repo = repo
        key = hashlib.sha256(repo.common_dir.encode()).hexdigest()[:16]
        self.dir = os.path.join(home(), key)

    def path(self, name: str) -> str:
        os.makedirs(self.dir, exist_ok=True)
        return os.path.join(self.dir, name)

    def config(self) -> Dict[str, Any]:
        merged = {**DEFAULTS, **read_json(os.path.join(home(), "config.json"), {})}
        merged.update(read_json(self.path("config.json"), {}))
        return merged

    # failed attempts, counted per worktree root
    def attempts(self) -> int:
        return int(read_json(self.path("attempts.json"), {}).get(self.repo.root, 0))

    def set_attempts(self, n: int) -> None:
        data = read_json(self.path("attempts.json"), {})
        if n > 0:
            data[self.repo.root] = n
        else:
            data.pop(self.repo.root, None)
        write_json(self.path("attempts.json"), data)

    # approvals, one fingerprint each, used once
    def approved(self) -> list:
        return read_json(self.path("approved.json"), [])

    def add_approval(self, fp: str) -> None:
        write_json(self.path("approved.json"), self.approved() + [fp])

    def consume_approval(self, fp: str) -> None:
        write_json(self.path("approved.json"), [a for a in self.approved() if a != fp])

    def pending(self) -> Any:
        return read_json(self.path("pending.json"), None)

    def set_pending(self, data: Any) -> None:
        if data is None:
            try:
                os.remove(self.path("pending.json"))
            except OSError:
                pass
        else:
            write_json(self.path("pending.json"), data)

    def write_text(self, name: str, text: str, mode: str = "w") -> None:
        with open(self.path(name), mode) as f:
            f.write(text)

    def read_text(self, name: str) -> str:
        try:
            with open(self.path(name)) as f:
                return f.read()
        except OSError:
            return ""
