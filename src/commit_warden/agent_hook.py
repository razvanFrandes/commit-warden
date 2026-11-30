"""Hook for agent tool calls (Claude Code PreToolUse, Codex hooks).

Reads the tool call as JSON on stdin. Exit 2 with a reason on stderr refuses it;
exit 0 lets it through. It refuses commands that go around the commit gate and
writes to the gate itself. It is a speed bump, not a sandbox: a determined
agent can build a path piece by piece. The commit hook is the real gate.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sys
from typing import Any, Dict, List

from . import state
from .gitrepo import Repo

SHELL_TOOLS = ("Bash", "shell", "local_shell", "exec_command")
SAFE_VERBS = r"(check|allow|unlock|audit|status|stats|install|help|-h|--help|--version)"
EXE = r"(?:commit-warden|warden|python3?\s+-m\s+commit_warden)"

BYPASS = [
    (re.compile(r"\bgit\b[^|;&]*\b(commit|merge|rebase|cherry-pick|am|revert)\b[^|;&]*\s--no-verify\b"),
     "--no-verify skips the commit gate"),
    (re.compile(r"\bgit\b[^|;&]*\bcommit\b(?:[^|;&]*\s)-[a-mo-zA-Z]*n[a-zA-Z]*(\s|$)"),
     "commit -n skips the commit gate"),
    (re.compile(r"core\.hooksPath"), "changing core.hooksPath turns the commit gate off"),
    (re.compile(r"\bWARDEN_HOME\b"), "the warden's settings are not yours to change"),
    (re.compile(rf"\b{EXE}\s+uninstall\b"), "only a person removes the warden"),
]  # fmt: skip
WRITES = re.compile(
    r">|\b(rm|mv|cp|tee|sed|touch|chmod|chown|ln|dd|truncate|install|rsync|python3?|node|perl|ruby|open|vi|vim|nano)\b"
)
SAFE_CALL = re.compile(rf"\b{EXE}\s+{SAFE_VERBS}\b")


def protected_paths() -> List[str]:
    """The warden's home, its installed package, and its commands on PATH."""
    paths = [state.home(), os.path.dirname(os.path.realpath(__file__))]
    for name in ("commit-warden", "warden"):
        found = shutil.which(name)
        if found:
            paths.append(os.path.realpath(found))
    return paths


def _protected_rx() -> re.Pattern[str]:
    """Any spelling of a protected path in a shell command: absolute, ~/ or $HOME/, or a hooks dir."""
    user = os.path.expanduser("~")
    parts = []
    for p in protected_paths():
        parts.append(re.escape(p))
        if p.startswith(user + os.sep):
            parts += [re.escape("~" + p[len(user) :]), re.escape("$HOME" + p[len(user) :])]
    parts.append(r"\.git/hooks/")
    return re.compile("|".join(parts))


def guarded(cwd: str) -> bool:
    """Whether the repository at cwd has the warden's commit hook."""
    repo = Repo.at(cwd)
    if not repo:
        return False
    try:
        with open(repo.hook_path()) as f:
            return state.MARK in f.read()
    except OSError:
        return False


def shell_reason(command: str, cwd: str) -> str | None:
    why = next((w for rx, w in BYPASS if rx.search(command)), None)
    if why and "WARDEN" not in command and "uninstall" not in command and not guarded(cwd):
        why = None  # skipping hooks is fine where there is no gate
    if why:
        return why
    rest = SAFE_CALL.sub(" ", command)
    if _protected_rx().search(rest) and WRITES.search(rest):
        return "the warden, its hook and its state are not yours to change"
    return None


FILE_REASON = "the warden and its hook are not yours to change"


def file_reason(path: str, cwd: str) -> str | None:
    """Edit/Write-style tools: refuse a target inside a hooks dir or a protected path."""
    if not path:
        return None
    full = os.path.realpath(os.path.join(cwd, os.path.expanduser(path)))
    if "/.git/hooks/" in full + "/" or any(full == p or full.startswith(p + os.sep) for p in protected_paths()):
        return FILE_REASON
    return None


def patch_reason(patch: str) -> str | None:
    """Patch-style tools (Codex apply_patch): refuse a patch that names a protected path."""
    return FILE_REASON if patch and _protected_rx().search(patch) else None


def _first(args: Dict[str, Any], *keys: str) -> str:
    """The first non-empty value among keys, as text; a list (argv) is joined with spaces."""
    value = next((args[k] for k in keys if args.get(k)), "")
    return " ".join(map(str, value)) if isinstance(value, list) else str(value)


def decide(data: Dict[str, Any]) -> str | None:
    """The reason to refuse this tool call, or None to let it through."""
    args = data.get("tool_input") or {}
    args = args if isinstance(args, dict) else {"input": str(args)}
    cwd = data.get("cwd") or os.getcwd()
    if data.get("tool_name", "") in SHELL_TOOLS:
        return shell_reason(_first(args, "command", "cmd"), cwd)
    target = _first(args, "file_path", "path", "notebook_path")
    return file_reason(target, cwd) or patch_reason(_first(args, "input", "patch"))


def main(stdin=sys.stdin) -> int:
    try:
        data = json.load(stdin)
    except ValueError:
        return 0  # not a tool call we understand; the commit hook still gates the commit
    why = decide(data if isinstance(data, dict) else {})
    if not why:
        return 0
    state.log({"event": "bypass-refused", "repo": os.path.basename(data.get("cwd") or ""), "why": why})
    sys.stderr.write(
        f"commit-warden: refused, {why}. If a check blocks you, fix the cause "
        "or run `commit-warden allow` so a person decides.\n"
    )
    return 2
