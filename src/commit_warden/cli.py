"""Command line entry point."""

from __future__ import annotations

import argparse
from typing import List

from . import __version__, agent_hook, commands

DESCRIPTION = """\
A commit gate for coding agents. It blocks a commit that deletes or weakens
existing tests, edits lint/test/CI configuration, switches checks off for a
whole file, or contains a secret; then it runs the project's own checks.

A person can accept a finding with `allow` (a dialog, tied to that exact
change). A failing check cannot be accepted: it has to pass. After too many
failed commits the repository closes until a person runs `unlock`.
Settings and state live outside the project (~/.commit-warden).
"""


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="commit-warden", description=DESCRIPTION,
                                formatter_class=argparse.RawDescriptionHelpFormatter)  # fmt: skip
    p.add_argument("--version", action="version", version=f"commit-warden {__version__}")
    sub = p.add_subparsers(dest="cmd", metavar="COMMAND")
    sub.add_parser("install", help="add the pre-commit hook to a repository").add_argument("folder", nargs="?")
    sub.add_parser("uninstall", help="remove the hook (a person has to agree)").add_argument("folder", nargs="?")
    sub.add_parser("check", help="run by the hook; exit 0 lets the commit through")
    sub.add_parser("allow", help="ask a person to accept what the last check blocked")
    sub.add_parser("unlock", help="ask a person to reopen commits after too many failures")
    sub.add_parser("status", help="what is installed here and what would run")
    sub.add_parser("audit", help="commits that did not pass through the gate").add_argument("range", nargs="?")
    sub.add_parser("stats", help="which rules block most, from the log").add_argument("--days", type=int, default=30)
    sub.add_parser("hook", help="agent tool hook (Claude Code, Codex): reads JSON on stdin")
    return p


def main(argv: List[str] | None = None) -> int:
    p = parser()
    a = p.parse_args(argv)
    run = {
        "install": lambda: commands.install(a.folder),
        "uninstall": lambda: commands.uninstall(a.folder),
        "check": commands.check,
        "allow": commands.allow,
        "unlock": commands.unlock,
        "status": commands.status,
        "audit": lambda: commands.audit(a.range),
        "stats": lambda: commands.stats(a.days),
        "hook": agent_hook.main,
    }.get(a.cmd)
    if not run:
        p.print_help()
        return 0
    return run()
