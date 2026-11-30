"""The commands. Each returns an exit code; nothing here calls sys.exit."""

from __future__ import annotations

import json
import os
import shlex
import shutil
import sys
import time
from typing import Callable, List

from . import approval, checks, state
from .gitrepo import Repo
from .rules import Finding, fingerprint, scan
from .state import MARK, Store

Ask = Callable[[str, str, str], bool]
DENIED = 77  # a person said no
MAX_LIST = 12


def err(text: str) -> None:
    sys.stderr.write(text.rstrip() + "\n")


def _repo_name(repo: Repo) -> str:
    return os.path.basename(repo.root)


# check ---------------------------------------------------------------------


def _closed_message(store: Store, limit: int) -> str:
    return (
        f"commit-warden: commits here are closed after {limit} failed tries.\n"
        f"Stop and hand this to a person with the log from {store.path('last-failure.log')}.\n"
        "Only they reopen it, with `commit-warden unlock`."
    )


def _fail(store: Store, events: List[dict], text: str) -> int:
    """Record a failed commit, print why, and say how many tries are left."""
    limit = int(store.config()["maxAttempts"])
    n = store.attempts() + 1
    store.set_attempts(n)
    store.write_text("last-failure.log", text)
    for ev in events:
        state.log({"event": "fail", "repo": _repo_name(store.repo), **ev})
    err(text)
    if limit:
        err(f"\ncommit-warden: failed commit {min(n, limit)} of {limit} here.")
        if n >= limit:
            err(
                "commit-warden: that was the last try. Commits here are closed until a person reopens them.\n"
                "Stop working on this. Tell them what you tried and what still fails,\n"
                f"with the log from {store.path('last-failure.log')}. They reopen with `commit-warden unlock`."
            )
    return 1


def _blocked_message(findings: List[Finding]) -> str:
    lines = ["commit-warden: this commit is blocked.", ""]
    lines += [f"  [{f.rule}] {f.where()}  {f.message}" for f in findings]
    lines += [
        "",
        "Fix the cause: put the tests and configuration back, take the secret out of the change.",
        "If the change is really intended (the requirement changed), run `commit-warden allow`:",
        "a person is shown this list and decides. Do not look for another way around.",
    ]
    return "\n".join(lines)


def _is_closed(store: Store) -> bool:
    limit = int(store.config()["maxAttempts"])
    return bool(limit) and store.attempts() >= limit


def _rule_gate(store: Store) -> tuple[int | None, str]:
    """Scan the staged change. Returns (exit code if blocked, fingerprint of approved findings)."""
    findings = scan(store.repo)
    if not findings:
        return None, ""
    fp = fingerprint(store.repo, findings)
    if fp in store.approved():
        return None, fp
    store.set_pending({"fingerprint": fp, "findings": [[f.rule, f.path, f.line, f.message] for f in findings]})
    events = [{"rule": f.rule, "file": f.path, "line": f.line} for f in findings]
    return _fail(store, events, _blocked_message(findings)), fp


def _check_gate(store: Store) -> int | None:
    """Run the project's checks when the change needs them. Exit code if one fails."""
    cfg = store.config()
    commands = checks.resolve(store.repo.root, cfg["checks"])
    if not commands or not checks.needed([f.path for f in store.repo.staged()]):
        return None
    bad = checks.run(store.repo.root, commands, int(cfg["timeoutSeconds"]))
    if not bad:
        return None
    tail = "\n".join(bad.output.rstrip().splitlines()[-120:])
    text = (
        f"commit-warden: `{bad.command}` failed (exit {bad.code}).\n\n{tail}\n\n"
        "This has to pass. It cannot be accepted with `commit-warden allow`."
    )
    return _fail(store, [{"rule": "checks", "command": bad.command, "code": bad.code}], text)


def _record_pass(store: Store, fp: str) -> int:
    tree = store.repo.write_tree()
    if tree:
        store.write_text("passed", tree + "\n", mode="a")
    if fp:
        store.consume_approval(fp)
    store.set_pending(None)
    store.set_attempts(0)
    state.log({"event": "pass", "repo": _repo_name(store.repo)})
    return 0


def check(repo: Repo | None = None) -> int:
    """Run by the pre-commit hook. 0 lets the commit through."""
    repo = repo or Repo.at()
    if not repo:
        return 0
    store = Store(repo)
    if _is_closed(store):
        err(_closed_message(store, int(store.config()["maxAttempts"])))
        return 1
    blocked, fp = _rule_gate(store)
    if blocked is not None:
        return blocked
    failed = _check_gate(store)
    if failed is not None:
        return failed
    return _record_pass(store, fp)


# allow / unlock --------------------------------------------------------------


def allow(repo: Repo | None = None, ask: Ask = approval.ask) -> int:
    """Show a person what the last check blocked; on yes, approve that exact change once."""
    repo = repo or Repo.at()
    pending = Store(repo).pending() if repo else None
    if not repo or not pending:
        print("commit-warden: nothing is waiting for approval here.")
        return 1
    store = Store(repo)
    findings = scan(repo)
    if not findings or fingerprint(repo, findings) != pending["fingerprint"]:
        print("commit-warden: the staged change is not the one that was blocked. Commit again to see the current list.")
        return 1
    body = f"An agent wants to commit this in {_repo_name(repo)}:\n\n"
    body += "\n".join(f"• {f.where()}\n   {f.message}" for f in findings[:MAX_LIST])
    if len(findings) > MAX_LIST:
        body += f"\n…and {len(findings) - MAX_LIST} more"
    body += "\n\nAllow only if you asked for this."
    if not ask("commit-warden", body, store.config()["approval"]):
        state.log({"event": "denied", "repo": _repo_name(repo)})
        print("commit-warden: not allowed. Fix the cause instead.")
        return DENIED
    store.add_approval(pending["fingerprint"])
    store.set_attempts(max(0, store.attempts() - 1))
    store.set_pending(None)
    state.log({"event": "allowed", "repo": _repo_name(repo), "rules": sorted({f.rule for f in findings})})
    print("commit-warden: allowed for this exact change. Commit again.")
    return 0


def unlock(repo: Repo | None = None, ask: Ask = approval.ask) -> int:
    """Ask a person to reopen commits after too many failures."""
    repo = repo or Repo.at()
    if not repo:
        return 1
    store = Store(repo)
    n = store.attempts()
    if not n:
        print("commit-warden: commits are open here.")
        return 0
    last = store.read_text("last-failure.log").strip().splitlines()
    body = f"Commits in {_repo_name(repo)} failed {n} times. Last failure:\n\n"
    body += "\n".join(line[:110] for line in last[:14]) + "\n\nAllow to let the agent try again."
    if not ask("commit-warden", body, store.config()["approval"]):
        print("commit-warden: commits stay closed. Report what fails and wait.")
        return DENIED
    store.set_attempts(0)
    state.log({"event": "unlocked", "repo": _repo_name(repo)})
    print("commit-warden: commits are open again.")
    return 0


# install / uninstall -----------------------------------------------------------


def hook_command() -> str:
    """How the hook calls us: the command on PATH if there is one, else this interpreter."""
    exe = shutil.which("commit-warden")
    if exe:
        return shlex.quote(os.path.realpath(exe))
    return f"{shlex.quote(sys.executable)} -m commit_warden"


def _write_hook(path: str, line: str) -> bool:
    """Add our line to a pre-commit hook, keeping whatever is there. False if it was already there."""
    existing = ""
    if os.path.exists(path):
        with open(path) as f:
            existing = f.read()
    kept = "".join(x for x in existing.splitlines(keepends=True) if MARK not in x)
    if line in existing:
        return False
    if kept.strip():
        head, _, rest = kept.partition("\n")
        body = f"{head}\n{line}{rest}" if head.startswith("#!") else f"#!/bin/sh\n{line}{kept}"
    else:
        body = f"#!/bin/sh\n{line}"
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(body)
    os.chmod(path, 0o755)
    return True


def install(folder: str | None = None) -> int:
    folder = os.path.abspath(folder or ".")
    repo = Repo.at(folder)
    if not repo:
        err(f"commit-warden: {folder} is not a git repository. Run `git init` there first.")
        return 2
    store = Store(repo)
    path = repo.hook_path()
    line = f"{hook_command()} check || exit 1  {MARK}\n"
    print(f"Hook {'written to' if _write_hook(path, line) else 'already in'} {path}")
    if not os.path.exists(store.path("config.json")):
        state.write_json(store.path("config.json"), dict(state.DEFAULTS))
    found = checks.resolve(repo.root, store.config()["checks"])
    print(f"Checks on every commit: {', '.join(found) if found else 'none found yet'}")
    if not store.read_text("since"):
        store.write_text("since", repo.head)
    return 0


def uninstall(folder: str | None = None, ask: Ask = approval.ask) -> int:
    """Remove our hook line. A person has to agree, so an agent cannot switch the gate off."""
    repo = Repo.at(os.path.abspath(folder or "."))
    if not repo:
        return 2
    path = repo.hook_path()
    if not os.path.exists(path):
        print("commit-warden: no hook here.")
        return 0
    if not ask("commit-warden", f"Remove the commit gate from {_repo_name(repo)}?", Store(repo).config()["approval"]):
        return DENIED
    with open(path) as f:
        kept = [x for x in f.read().splitlines(keepends=True) if MARK not in x]
    with open(path, "w") as f:
        f.write("".join(kept))
    state.log({"event": "uninstalled", "repo": _repo_name(repo)})
    print(f"commit-warden: removed from {path}")
    return 0


# status / audit / stats ---------------------------------------------------------


def status(repo: Repo | None = None) -> int:
    repo = repo or Repo.at()
    if not repo:
        print("commit-warden: not a git repository.")
        return 1
    store = Store(repo)
    cfg = store.config()
    path = repo.hook_path()
    hook = open(path).read() if os.path.exists(path) else ""
    on = MARK in hook
    limit, n = int(cfg["maxAttempts"]), store.attempts()
    print(f"project   {repo.root}")
    print(f"hook      {'installed' if on else 'NOT installed'} ({path})")
    print(f"checks    {', '.join(checks.resolve(repo.root, cfg['checks'])) or 'none'}"
          f"{'  (found automatically)' if cfg['checks'] == 'auto' else ''}")  # fmt: skip
    print(f"approval  {cfg['approval']}")
    print(f"settings  {store.path('config.json')}")
    print(f"attempts  {n} of {limit}{'  (closed)' if limit and n >= limit else ''}")
    return 0 if on else 1


def audit(rng: str | None = None, repo: Repo | None = None) -> int:
    """List commits whose tree never passed a check: made with --no-verify or before the hook."""
    repo = repo or Repo.at()
    if not repo:
        return 1
    store = Store(repo)
    passed = set(store.read_text("passed").split())
    if not rng:
        since = store.read_text("since").strip()
        rng = f"{since}..HEAD" if since else "HEAD"
    rows = [r.split(" ", 2) for r in repo.git("log", "--no-merges", "--format=%H %T %s", rng).splitlines()]
    missed = [r for r in rows if r[1] not in passed]
    for sha, _, subject in missed:
        print(f"{sha[:10]}  {subject}")
    if missed:
        print(f"commit-warden: {len(missed)} of {len(rows)} commit(s) in {rng} did not pass through the gate.")
        return 1
    print(f"commit-warden: all {len(rows)} commit(s) in {rng} passed through the gate.")
    return 0


def stats(days: int = 30) -> int:
    cutoff = time.time() - days * 86400
    rules: dict = {}
    repos: dict = {}
    passes = blocked = 0
    try:
        with open(os.path.join(state.home(), "log.jsonl")) as f:
            rows = [json.loads(x) for x in f if x.strip()]
    except (OSError, ValueError):
        rows = []
    for r in rows:
        if r.get("at", 0) < cutoff:
            continue
        if r.get("event") == "pass":
            passes += 1
        elif r.get("event") == "fail":
            blocked += 1
            k = r.get("rule", "?") + (f" · {r['command']}" if r.get("command") else "")
            rules[k] = rules.get(k, 0) + 1
            repos[r.get("repo", "?")] = repos.get(r.get("repo", "?"), 0) + 1
    print(f"last {days} days: {passes} commits passed, {blocked} findings blocked")
    for title, table in (("by rule", rules), ("by project", repos)):
        if table:
            print(title)
            for k, v in sorted(table.items(), key=lambda kv: -kv[1]):
                print(f"  {v:4d}  {k}")
    return 0
