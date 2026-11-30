from commit_warden.rules import scan, secret_in


def rules_of(project):
    return [(f.rule, f.path) for f in scan(project.repo)]


# secrets -----------------------------------------------------------------------


def test_finds_aws_key(project):
    project.write("app.py", 'key = "AKIAABCDEFGHIJKLMNOP"\n')
    assert ("secret", "app.py") in rules_of(project)


def test_finds_assigned_secret(project):
    project.write("config.js", 'const apiKey = "q8Zr2LmXv0Pw9TkS3nYb"\n')
    assert ("secret", "config.js") in rules_of(project)


def test_ignores_placeholder_secret(project):
    project.write("config.js", 'const apiKey = "your-api-key-goes-here-123"\n')
    assert rules_of(project) == []


def test_blocks_env_file_but_not_example(project):
    project.write(".env", "A=1\n")
    project.write(".env.example", "A=\n")
    assert rules_of(project) == [("secret", ".env")]


def test_secret_in_names_the_pattern():
    assert secret_in("-----BEGIN RSA PRIVATE KEY-----") == "private-key"
    assert secret_in("nothing here") == ""


# tests ---------------------------------------------------------------------------


def test_new_test_file_is_free(project):
    project.write("tests/test_new.py", "def test_a():\n    assert 1\n")
    assert rules_of(project) == []


def test_deleting_existing_test_is_blocked(project):
    project.write("tests/test_a.py", "def test_a():\n    assert 1\n")
    project.commit()
    project.delete("tests/test_a.py")
    assert rules_of(project) == [("tests", "tests/test_a.py")]


def test_removing_assertion_from_existing_test_is_blocked(project):
    project.write("src/a.test.ts", "it('a', () => {\n  expect(a()).toBe(1)\n})\n")
    project.commit()
    project.write("src/a.test.ts", "it('a', () => {\n})\n")
    found = scan(project.repo)
    assert [f.rule for f in found] == ["tests"]
    assert "1 line(s)" in found[0].message


def test_adding_to_existing_test_is_fine(project):
    project.write("src/a.test.ts", "it('a', () => {\n  expect(a()).toBe(1)\n})\n")
    project.commit()
    project.write("src/a.test.ts", "it('a', () => {\n  expect(a()).toBe(1)\n  expect(b()).toBe(2)\n})\n")
    assert rules_of(project) == []


def test_skip_marker_in_test_is_blocked(project):
    project.write("src/b.spec.ts", "it.skip('b', () => {})\n")
    assert rules_of(project) == [("tests", "src/b.spec.ts")]


def test_skip_marker_outside_tests_is_ignored(project):
    project.write("docs/how.ts", "// write it.skip('x') to skip\n")
    assert rules_of(project) == []


def test_pytest_skip_and_todo_are_blocked(project):
    project.write("tests/test_c.py", "import pytest\n@pytest.mark.skip\ndef test_c():\n    pass\n")
    project.write("src/d.test.js", "it.todo('later')\n")
    assert sorted(r for r, _ in rules_of(project)) == ["tests", "tests"]


def test_renamed_test_keeps_its_lines(project):
    project.write("tests/test_a.py", "def test_a():\n    assert 1\n")
    project.commit()
    project.git("mv", "tests/test_a.py", "tests/test_b.py")
    assert rules_of(project) == []


# config and disables ---------------------------------------------------------------


def test_editing_existing_config_is_blocked(project):
    project.write("vitest.config.ts", "export default {}\n")
    project.commit()
    project.write("vitest.config.ts", "export default { test: { exclude: ['**'] } }\n")
    assert rules_of(project) == [("config", "vitest.config.ts")]


def test_new_config_is_free(project):
    project.write(".github/workflows/ci.yml", "on: push\n")
    assert rules_of(project) == []


def test_changing_test_script_is_blocked(project):
    project.write("package.json", '{"scripts": {"test": "vitest run"}}\n')
    project.commit()
    project.write("package.json", '{"scripts": {"test": "echo ok"}}\n')
    found = scan(project.repo)
    assert [(f.rule, f.message) for f in found] == [("config", 'the "test" script is changed or removed')]


def test_whole_file_disable_is_blocked(project):
    project.write("src/x.ts", "// @ts-nocheck\nexport const x = 1\n")
    assert rules_of(project) == [("disable", "src/x.ts")]


def test_long_lines_are_skipped(project):
    project.write("dist/app.js", "AKIAABCDEFGHIJKLMNOP" + "a" * 3000 + "\n")
    assert rules_of(project) == []


def test_binary_files_are_skipped(project):
    project.write("img.bin", "AKIAABCDEFGHIJKLMNOP\0\0\0")
    assert rules_of(project) == []
