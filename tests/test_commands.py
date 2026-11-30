import json
import os

from commit_warden import commands, state
from commit_warden.state import Store


def yes(*_):
    return True


def no(*_):
    return False


def block_something(project):
    project.write("tests/test_a.py", "def test_a():\n    assert 1\n")
    project.commit()
    project.delete("tests/test_a.py")


# check, allow --------------------------------------------------------------------


def test_clean_change_passes(no_checks):
    no_checks.write("src/a.py", "x = 1\n")
    assert commands.check(no_checks.repo) == 0


def test_finding_blocks_and_records_pending(no_checks, capsys):
    block_something(no_checks)
    assert commands.check(no_checks.repo) == 1
    assert "this commit is blocked" in capsys.readouterr().err
    assert Store(no_checks.repo).pending()["fingerprint"]


def test_allow_approves_exactly_once(no_checks):
    block_something(no_checks)
    commands.check(no_checks.repo)
    assert commands.allow(no_checks.repo, ask=yes) == 0
    assert commands.check(no_checks.repo) == 0
    # the approval was used up: the same finding blocks again
    assert commands.check(no_checks.repo) == 1


def test_denied_approval(no_checks):
    block_something(no_checks)
    commands.check(no_checks.repo)
    assert commands.allow(no_checks.repo, ask=no) == commands.DENIED
    assert commands.check(no_checks.repo) == 1


def test_approval_does_not_cover_a_different_change(no_checks):
    block_something(no_checks)
    commands.check(no_checks.repo)
    no_checks.write("tests/test_other.py", "def test_o():\n    assert 1\n")
    no_checks.commit()
    no_checks.write("tests/test_other.py", "def test_o():\n    pass\n")
    assert commands.allow(no_checks.repo, ask=yes) == 1  # staged change differs from the blocked one


def test_allow_with_nothing_pending(no_checks):
    assert commands.allow(no_checks.repo, ask=yes) == 1


# project checks and the attempt limit ----------------------------------------------


def set_checks(project, cmds, **extra):
    state.write_json(Store(project.repo).path("config.json"), {"checks": cmds, **extra})


def test_failing_check_blocks(project, capsys):
    set_checks(project, ["exit 3"])
    project.write("src/a.py", "x = 1\n")
    assert commands.check(project.repo) == 1
    assert "failed (exit 3)" in capsys.readouterr().err


def test_docs_only_change_skips_checks(project):
    set_checks(project, ["exit 3"])
    project.write("notes.md", "words\n")
    assert commands.check(project.repo) == 0


def test_closes_after_max_attempts_and_unlocks(project, capsys):
    set_checks(project, ["exit 1"], maxAttempts=2)
    project.write("src/a.py", "x = 1\n")
    assert commands.check(project.repo) == 1
    assert commands.check(project.repo) == 1
    assert "last try" in capsys.readouterr().err
    set_checks(project, [], maxAttempts=2)
    assert commands.check(project.repo) == 1  # closed even though the checks would pass now
    assert commands.unlock(project.repo, ask=no) == commands.DENIED
    assert commands.unlock(project.repo, ask=yes) == 0
    assert commands.check(project.repo) == 0


def test_passing_resets_attempts(project):
    set_checks(project, ["exit 1"])
    project.write("src/a.py", "x = 1\n")
    commands.check(project.repo)
    set_checks(project, [])
    assert commands.check(project.repo) == 0
    assert Store(project.repo).attempts() == 0


def test_check_timeout(project, capsys):
    set_checks(project, ["sleep 5"], timeoutSeconds=1)
    project.write("src/a.py", "x = 1\n")
    assert commands.check(project.repo) == 1
    assert "timed out" in capsys.readouterr().err


# install, the real hook, audit, uninstall --------------------------------------------


def test_install_is_idempotent_and_keeps_existing_hook(no_checks):
    path = no_checks.repo.hook_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write("#!/bin/sh\necho existing\n")
    assert commands.install(no_checks.root) == 0
    assert commands.install(no_checks.root) == 0
    text = open(path).read()
    assert text.count(state.MARK) == 1
    assert "echo existing" in text
    assert text.startswith("#!/bin/sh\n")


def test_real_commit_goes_through_the_hook(no_checks):
    commands.install(no_checks.root)
    block_something(no_checks)
    r = no_checks.commit("drop test", verify=True)
    assert r.returncode != 0
    assert "this commit is blocked" in r.stderr
    no_checks.git("reset", "-q", "HEAD", "--", "tests/test_a.py")
    no_checks.git("checkout", "--", "tests/test_a.py")
    no_checks.write("src/ok.py", "x = 1\n")
    assert no_checks.commit("fine", verify=True).returncode == 0


def test_audit_finds_commits_that_skipped_the_gate(no_checks, capsys):
    commands.install(no_checks.root)
    no_checks.write("src/a.py", "x = 1\n")
    assert no_checks.commit("went through", verify=True).returncode == 0
    no_checks.write("src/b.py", "y = 2\n")
    no_checks.commit("went around")  # --no-verify
    capsys.readouterr()
    assert commands.audit(repo=no_checks.repo) == 1
    out = capsys.readouterr().out
    assert "went around" in out and "went through" not in out
    assert "1 of 2 commit(s)" in out


def test_uninstall_needs_a_person(no_checks):
    commands.install(no_checks.root)
    path = no_checks.repo.hook_path()
    assert commands.uninstall(no_checks.root, ask=no) == commands.DENIED
    assert state.MARK in open(path).read()
    assert commands.uninstall(no_checks.root, ask=yes) == 0
    assert state.MARK not in open(path).read()


def test_install_outside_git(tmp_path, home):
    assert commands.install(str(tmp_path)) == 2


def test_status(no_checks, capsys):
    assert commands.status(no_checks.repo) == 1
    commands.install(no_checks.root)
    assert commands.status(no_checks.repo) == 0
    assert "installed" in capsys.readouterr().out


def test_stats_counts_the_log(no_checks, home, capsys):
    block_something(no_checks)
    commands.check(no_checks.repo)
    no_checks.git("reset", "-q", "--hard")
    no_checks.write("src/a.py", "x = 1\n")
    commands.check(no_checks.repo)
    capsys.readouterr()
    commands.stats(30)
    out = capsys.readouterr().out
    assert "1 commits passed, 1 findings blocked" in out
    rows = [json.loads(x) for x in open(home / "log.jsonl")]
    assert {r["event"] for r in rows} == {"fail", "pass"}
