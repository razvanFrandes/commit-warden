import json

from commit_warden import approval, checks


def write(tmp_path, name, text=""):
    (tmp_path / name).write_text(text)


def test_detects_npm_scripts(tmp_path):
    write(tmp_path, "package.json", json.dumps({"scripts": {"test": "vitest run", "lint": "eslint .", "dev": "vite"}}))
    assert checks.detect(str(tmp_path)) == ["npm run lint", "npm run test"]


def test_detects_pnpm_and_skips_watch_and_placeholder(tmp_path):
    write(tmp_path, "package.json", json.dumps({"scripts": {"test": "vitest --watch", "typecheck": "tsc"}}))
    write(tmp_path, "pnpm-lock.yaml")
    assert checks.detect(str(tmp_path)) == ["pnpm run typecheck"]
    write(tmp_path, "package.json", json.dumps({"scripts": {"test": 'echo "Error: no test specified" && exit 1'}}))
    assert checks.detect(str(tmp_path)) == []


def test_detects_python_go_rust(tmp_path):
    for marker, expected in (("pyproject.toml", "python3 -m pytest -q"), ("go.mod", "go test ./..."),
                             ("Cargo.toml", "cargo test --quiet")):  # fmt: skip
        d = tmp_path / marker.replace(".", "_")
        d.mkdir()
        (d / marker).write_text("")
        assert expected in checks.detect(str(d))


def test_resolve_explicit_list(tmp_path):
    assert checks.resolve(str(tmp_path), ["make test"]) == ["make test"]


def test_docs_only():
    assert not checks.needed(["README.md", "backlog/task-1.md"])
    assert checks.needed(["README.md", "src/a.ts"])


def test_never_method_refuses(capsys):
    assert approval.ask("t", "b", "never") is False
    assert "no way to ask a person" in capsys.readouterr().err


def test_auto_without_any_dialog_refuses(monkeypatch, capsys):
    monkeypatch.setattr(approval, "dialog", lambda *a: None)
    assert approval.ask("t", "b", "auto") is False


def test_linux_without_display_has_no_dialog(monkeypatch):
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    assert approval._linux("t", "b") is None


def test_dialog_answer_is_used(monkeypatch):
    monkeypatch.setattr(approval, "dialog", lambda *a: True)
    assert approval.ask("t", "b", "auto") is True
