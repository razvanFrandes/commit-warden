# Changelog

## 0.1.0 (unreleased)

First public version, extracted from a personal guard used daily with Claude Code and Codex.

- Rules: deleted or rewritten existing tests, skip/only/todo markers, check config edits, guarded `package.json` scripts, whole-file disables, secrets and `.env` files.
- Runs the project's own checks (npm/pnpm/yarn/bun scripts, pytest, go, cargo, phpunit); a failing check cannot be approved.
- Approval bound to a hash of the findings and staged content, used once. Dialog on macOS and Linux desktops, or a typed code on the terminal.
- Repository closes after `maxAttempts` failed commits until a person unlocks it.
- Agent tool hook for Claude Code and Codex (shell, Edit/Write and apply_patch).
- `status`, `audit`, `stats`, `uninstall` (needs a person).
