"""The project's own test, lint and typecheck commands. A failure here cannot be approved."""

from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass
from typing import List

from .gitrepo import GIT_ENV_VARS
from .state import read_json

DOCS_ONLY = re.compile(r"(^|/)backlog/|\.(md|mdx|txt|rst)$", re.I)
LOCKFILE_RUNNERS = (
    ("pnpm-lock.yaml", "pnpm run"),
    ("bun.lockb", "bun run"),
    ("bun.lock", "bun run"),
    ("yarn.lock", "yarn"),
    ("vp.lock", "vp run"),
)
SCRIPT_ORDER = ("typecheck", "check-types", "lint", "test")


@dataclass
class CheckFailure:
    command: str
    code: int
    output: str


# (files that must all exist, commands) for projects without a package.json; first match wins
ECOSYSTEMS = (
    (("pyproject.toml",), ["python3 -m pytest -q"]),
    (("pytest.ini",), ["python3 -m pytest -q"]),
    (("setup.cfg",), ["python3 -m pytest -q"]),
    (("go.mod",), ["go vet ./...", "go test ./..."]),
    (("Cargo.toml",), ["cargo test --quiet"]),
    (("composer.json", "vendor/bin/phpunit"), ["vendor/bin/phpunit"]),
)


def _usable_script(body: str) -> bool:
    return bool(body) and "no test specified" not in body and "--watch" not in body


def _node_checks(root: str, pkg: dict) -> List[str]:
    run = next((tool for lock, tool in LOCKFILE_RUNNERS if os.path.exists(os.path.join(root, lock))), "npm run")
    scripts = pkg.get("scripts") or {}
    return [f"{run} {name}" for name in SCRIPT_ORDER if _usable_script(str(scripts.get(name) or ""))]


def detect(root: str) -> List[str]:
    """Guess the checks from the project's files."""
    pkg = read_json(os.path.join(root, "package.json"), None)
    if isinstance(pkg, dict):
        return _node_checks(root, pkg)
    for files, commands in ECOSYSTEMS:
        if all(os.path.exists(os.path.join(root, f)) for f in files):
            return list(commands)
    return []


def resolve(root: str, setting) -> List[str]:
    return detect(root) if setting == "auto" else [str(c) for c in (setting or [])]


def needed(paths: List[str]) -> bool:
    """Checks run unless the change only touches docs."""
    return any(not DOCS_ONLY.search(p) for p in paths)


def run(root: str, commands: List[str], timeout: int) -> CheckFailure | None:
    env = {k: v for k, v in os.environ.items() if k not in GIT_ENV_VARS}
    for cmd in commands:
        print(f"commit-warden: running `{cmd}`", flush=True)
        try:
            r = subprocess.run(
                cmd, shell=True, cwd=root, env=env, capture_output=True, text=True, errors="replace", timeout=timeout
            )
            out, code = r.stdout + r.stderr, r.returncode
        except subprocess.TimeoutExpired as e:
            out = f"{e.stdout or ''}{e.stderr or ''}\n(timed out after {timeout}s)"
            code = 124
        if code != 0:
            return CheckFailure(cmd, code, out)
    return None
