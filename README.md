# commit-warden

**Your coding agent can't delete a failing test and call it done.**

commit-warden is a git pre-commit gate for repositories where AI coding agents (Claude Code, Codex, Cursor, Aider…) make commits. It blocks the shortcuts agents take when a check is red, and it runs your project's own checks. A person can accept a finding; the agent cannot.

```
$ git commit -m "fix flaky checkout test"
commit-warden: this commit is blocked.

  [tests] tests/checkout.test.ts  3 line(s) of an existing test are removed or rewritten
  [tests] tests/cart.test.ts:14  a test is skipped, focused or marked todo

Fix the cause: put the tests and configuration back, take the secret out of the change.
If the change is really intended (the requirement changed), run `commit-warden allow`:
a person is shown this list and decides. Do not look for another way around.

commit-warden: failed commit 1 of 3 here.
```

## Why

Agents are rewarded for green checks. When a test fails, the cheapest green is to delete the test, add `.skip`, loosen the lint config or commit with `--no-verify`. Hook managers (pre-commit, husky, lefthook) run your checks but don't know about these moves, and an agent can skip them. commit-warden is built around one rule: **the agent can ask, only a person can say yes.**

## Install

Python 3.9+, no dependencies.

```sh
uv tool install commit-warden      # or: pipx install commit-warden
cd your-repo
commit-warden install
```

`install` adds one line to `.git/hooks/pre-commit` (keeping any hook already there) and picks up your checks: `test`, `lint`, `typecheck` scripts from `package.json`, or pytest, `go test`, `cargo test`, phpunit.

## What it blocks

| Rule | What it looks at in the staged change | Can a person accept it? |
|---|---|---|
| `tests` | an existing test file deleted; lines removed or rewritten in an existing test; `.skip`, `.only`, `.todo`, `xit`, `@pytest.mark.skip`, `t.Skip()`, `@Disabled` added | yes |
| `config` | an existing lint, test-runner, CI or hook config edited or deleted; the `test`/`lint`/`typecheck` scripts in `package.json` changed | yes |
| `disable` | whole-file switches: `@ts-nocheck`, a bare `eslint-disable`, `# ruff: noqa`, `pylint: skip-file`… | yes |
| `secret` | private keys, cloud and API tokens, JWTs, passwords in URLs, assigned secrets, `.env` files | yes |
| `checks` | your project's own test, lint and typecheck commands | **no, it has to pass** |

"Existing" is measured from where your branch left `main`, so tests you write on the branch are yours to change.

## When a person has to decide

```sh
commit-warden allow    # shows the blocked list in a dialog; Allow approves this exact change, once
commit-warden unlock   # after 3 failed commits the repo closes; a person reopens it
```

- The approval is a SHA-256 of the findings and the staged content. Change one byte and it no longer applies; it is used up by the next commit.
- The dialog is native on macOS, zenity or kdialog on a Linux desktop. In a terminal-only setup, set `"approval": "tty"`: the person types a code shown on the terminal.
- After `maxAttempts` failed commits (default 3) the repository closes. The message tells the agent to stop and report to you, instead of trying a fourth workaround.

## Stop the agent from going around it

The commit hook is the gate. The agent hook is a speed bump in front of it: it refuses `git commit --no-verify`, `commit -n`, `core.hooksPath` changes, `commit-warden uninstall`, and writes to the hook, the settings or the warden itself.

Claude Code, in `~/.claude/settings.json` ([example](examples/claude-code/settings.json)):

```json
{ "hooks": { "PreToolUse": [ { "matcher": "Bash|Edit|Write|MultiEdit|NotebookEdit",
  "hooks": [ { "type": "command", "command": "commit-warden hook", "timeout": 5 } ] } ] } }
```

Codex, in `~/.codex/hooks.json` ([example](examples/codex/hooks.json)): the same, with the matcher `Bash|apply_patch|Edit|Write`.

## Settings

Settings and state live in `~/.commit-warden` (override with `WARDEN_HOME`), outside every repository, so nothing an agent commits can loosen them. `commit-warden status` prints the file for the current repo.

```json
{ "checks": "auto", "maxAttempts": 3, "timeoutSeconds": 900, "approval": "auto" }
```

`checks` is `"auto"` or a list of shell commands. `~/.commit-warden/config.json` sets defaults for every repo.

## See what happened

```sh
commit-warden status          # hook installed? which checks? how many tries left?
commit-warden audit           # commits since install that never passed the gate (--no-verify, other machines)
commit-warden stats --days 30 # which rules block most, per project
```

From the author's own repos, first week: 63 commits passed, 46 findings blocked, 40 of them agents changing tests.

## Limits, honestly

- **It is a safety net for agent mistakes, not a security boundary.** The agent hook matches commands with patterns; an agent determined to evade it can build a path piece by piece. The commit hook still runs, and `audit` shows commits that skipped it.
- The secret patterns are a short list. Run [gitleaks](https://github.com/gitleaks/gitleaks) next to it if secrets matter to you.
- Rewritten test lines are counted line by line, so a pure reformat of an existing test needs an `allow`.
- It works alongside pre-commit, husky or lefthook; it adds one line to the hook they already use.

## Development

```sh
uv venv && uv pip install -e . pytest ruff
.venv/bin/pytest && .venv/bin/ruff check src tests
```

MIT licensed.
