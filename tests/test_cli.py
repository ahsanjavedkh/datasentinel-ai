from datasentinel.__main__ import main


def test_check_config_ok(example_config_path, monkeypatch, capsys):
    monkeypatch.setenv("SOURCE_API_KEY", "super-secret-value")
    monkeypatch.delenv("DESTINATION_API_TOKEN", raising=False)

    assert main(["check-config", "--config", str(example_config_path)]) == 0
    out = capsys.readouterr().out
    assert "Config OK" in out
    assert "SOURCE_API_KEY: set" in out
    assert "DESTINATION_API_TOKEN: NOT SET" in out
    assert "super-secret-value" not in out


def test_check_config_reads_dotenv(example_config_path, monkeypatch, capsys, tmp_path):
    monkeypatch.delenv("SOURCE_API_KEY", raising=False)
    (tmp_path / ".env").write_text("SOURCE_API_KEY=from-dotenv\n", encoding="utf-8")
    assert main(["check-config", "--config", str(example_config_path)]) == 0
    assert "SOURCE_API_KEY: set" in capsys.readouterr().out
    monkeypatch.delenv("SOURCE_API_KEY", raising=False)  # undo load_dotenv


def test_fetch_fails_cleanly_without_credentials(example_config_path, monkeypatch, capsys):
    monkeypatch.delenv("SOURCE_API_KEY", raising=False)
    assert main(["fetch", "--side", "source", "--config", str(example_config_path)]) == 1
    assert "SOURCE_API_KEY is not set" in capsys.readouterr().err


def test_compare_fails_cleanly_without_credentials(example_config_path, monkeypatch, capsys):
    monkeypatch.delenv("SOURCE_API_KEY", raising=False)
    assert main(["compare", "--no-save", "--config", str(example_config_path)]) == 1
    assert "SOURCE_API_KEY is not set" in capsys.readouterr().err


def test_check_config_missing_file(tmp_path, capsys):
    assert main(["check-config", "--config", str(tmp_path / "missing.yaml")]) == 1
    assert "not found" in capsys.readouterr().err
