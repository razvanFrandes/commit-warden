import io
import json
import os

from commit_warden import agent_hook, commands, state


def bash(cmd, cwd):
    return {"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": cwd}


def test_no_verify_refused_where_gated(no_checks):
    commands.install(no_checks.root)
    assert agent_hook.decide(bash("git commit --no-verify -m x", no_checks.root))
    assert agent_hook.decide(bash("git commit -nm x", no_checks.root))
    assert agent_hook.decide(bash("git config core.hooksPath /dev/null", no_checks.root))


def test_no_verify_allowed_where_not_gated(no_checks):
    assert agent_hook.decide(bash("git commit --no-verify -m x", no_checks.root)) is None


def test_settings_and_uninstall_always_refused(no_checks):
    assert agent_hook.decide(bash("WARDEN_HOME=/tmp/x git commit -m x", no_checks.root))
    assert agent_hook.decide(bash("commit-warden uninstall", no_checks.root))


def test_writes_to_state_refused_reads_allowed(no_checks, home):
    target = os.path.join(state.home(), "abc", "attempts.json")
    assert agent_hook.decide(bash(f"rm {target}", no_checks.root))
    assert agent_hook.decide(bash(f"echo '{{}}' > {target}", no_checks.root))
    assert agent_hook.decide(bash(f"cat {target}", no_checks.root)) is None


def test_hook_dir_writes_refused(no_checks):
    assert agent_hook.decide(bash("rm .git/hooks/pre-commit", no_checks.root))


def test_safe_warden_calls_allowed(no_checks):
    for verb in ("status", "allow", "stats --days 7", "check"):
        assert agent_hook.decide(bash(f"commit-warden {verb}", no_checks.root)) is None


def test_file_tools_cannot_touch_the_hook_or_state(no_checks, home):
    edit = {"tool_name": "Edit", "tool_input": {"file_path": os.path.join(no_checks.root, ".git/hooks/pre-commit")}}
    assert agent_hook.decide(edit)
    write = {"tool_name": "Write", "tool_input": {"file_path": os.path.join(state.home(), "x/config.json")}}
    assert agent_hook.decide(write)
    ok = {"tool_name": "Write", "tool_input": {"file_path": os.path.join(no_checks.root, "src/a.py")}}
    assert agent_hook.decide(ok) is None


def test_relative_file_path_resolves_against_cwd(no_checks):
    rel = {"tool_name": "Write", "tool_input": {"file_path": ".git/hooks/pre-commit"}, "cwd": no_checks.root}
    assert agent_hook.decide(rel)


def test_codex_apply_patch_on_hook_refused(no_checks):
    patch = "*** Begin Patch\n*** Update File: .git/hooks/pre-commit\n@@\n-x\n+y\n*** End Patch\n"
    data = {"tool_name": "apply_patch", "tool_input": {"input": patch}, "cwd": no_checks.root}
    assert agent_hook.decide(data)
    ok = patch.replace(".git/hooks/pre-commit", "src/a.py")
    assert agent_hook.decide({**data, "tool_input": {"input": ok}}) is None


def test_ordinary_commands_pass(no_checks):
    commands.install(no_checks.root)
    for cmd in ("git commit -m 'fix'", "npm test", "ls -la", "git status"):
        assert agent_hook.decide(bash(cmd, no_checks.root)) is None


def test_codex_shape_is_understood(no_checks):
    commands.install(no_checks.root)
    data = {"tool_name": "exec_command", "tool_input": {"cmd": ["git", "commit", "--no-verify"]}, "cwd": no_checks.root}
    assert agent_hook.decide(data)


def test_main_exit_codes(no_checks, capsys):
    commands.install(no_checks.root)
    refused = io.StringIO(json.dumps(bash("git commit --no-verify -m x", no_checks.root)))
    assert agent_hook.main(refused) == 2
    assert "refused" in capsys.readouterr().err
    assert agent_hook.main(io.StringIO("not json")) == 0
