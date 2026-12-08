"""Which AI provider is used, and how the .env file is loaded."""

from __future__ import annotations

import pytest

from app.ai import settings


@pytest.mark.parametrize("raw", ["true", "True", "1", "yes", "on", "TRUE"])
def test_test_mode_on(monkeypatch, raw):
    monkeypatch.setenv("TEST_MODE", raw)
    assert settings.test_mode() is True


@pytest.mark.parametrize("raw", ["false", "False", "0", "no", "off", "FALSE"])
def test_test_mode_off(monkeypatch, raw):
    monkeypatch.setenv("TEST_MODE", raw)
    assert settings.test_mode() is False


def test_test_mode_defaults_to_on_so_nothing_paid_is_called_by_accident(monkeypatch):
    monkeypatch.delenv("TEST_MODE", raising=False)
    assert settings.test_mode() is True


def test_test_mode_uses_groq_unless_cohere_is_chosen(monkeypatch):
    monkeypatch.setenv("TEST_MODE", "true")
    assert settings.provider_name() == "groq"
    monkeypatch.setenv("TEST_PROVIDER", "cohere")
    assert settings.provider_name() == "cohere"
    monkeypatch.setenv("TEST_PROVIDER", "something-else")
    assert settings.provider_name() == "groq"


def test_live_mode_uses_anthropic_whatever_the_test_provider_is(monkeypatch):
    monkeypatch.setenv("TEST_MODE", "false")
    monkeypatch.setenv("TEST_PROVIDER", "cohere")
    assert settings.provider_name() == "anthropic"


def test_a_key_is_needed_for_the_chosen_provider_only(monkeypatch):
    monkeypatch.setenv("TEST_MODE", "true")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "only-the-live-key")
    assert settings.is_configured() is False
    monkeypatch.setenv("GROQ_API_KEY", "a-groq-key")
    assert settings.is_configured() is True
    monkeypatch.setenv("TEST_MODE", "false")
    assert settings.is_configured() is True
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    assert settings.is_configured() is False


def test_a_blank_key_counts_as_missing(monkeypatch):
    monkeypatch.setenv("TEST_MODE", "true")
    monkeypatch.setenv("GROQ_API_KEY", "   ")
    assert settings.api_key("groq") is None
    assert settings.is_configured() is False


def test_models_have_defaults_and_can_be_changed(monkeypatch):
    for name in ("GROQ_MODEL", "COHERE_MODEL", "ANTHROPIC_MODEL"):
        monkeypatch.delenv(name, raising=False)
    assert settings.model("groq")
    assert settings.model("cohere")
    assert settings.model("anthropic")
    monkeypatch.setenv("GROQ_MODEL", "my-model")
    assert settings.model("groq") == "my-model"


def test_env_file_fills_missing_variables_only(tmp_path, monkeypatch):
    path = tmp_path / ".env"
    path.write_text(
        "# a comment\n\nTEST_MODE=false\nGROQ_API_KEY = \"quoted-key\"\nCOHERE_API_KEY='single'\n"
        "export ANTHROPIC_MODEL=model-x\nnot a pair\nKEEP=from-file\n", encoding="utf-8")
    for name in ("TEST_MODE", "GROQ_API_KEY", "COHERE_API_KEY", "ANTHROPIC_MODEL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("KEEP", "already-set")
    loaded = settings.load_env_file(path)
    assert loaded == 4
    assert settings.test_mode() is False
    assert settings.api_key("groq") == "quoted-key"
    assert settings.api_key("cohere") == "single"
    assert settings.model("anthropic") == "model-x"
    import os

    assert os.environ["KEEP"] == "already-set"
    for name in ("TEST_MODE", "GROQ_API_KEY", "COHERE_API_KEY", "ANTHROPIC_MODEL"):
        monkeypatch.delenv(name, raising=False)


def test_a_missing_env_file_is_fine(tmp_path):
    assert settings.load_env_file(tmp_path / "nope.env") == 0


def test_the_env_file_location_can_be_switched_off(monkeypatch):
    monkeypatch.setenv("STORES_ENV_FILE", "")
    assert settings.load_env_file() == 0


def test_the_env_file_is_never_printed_or_returned(tmp_path, capsys):
    path = tmp_path / ".env"
    path.write_text("GROQ_API_KEY=super-secret-value\n", encoding="utf-8")
    settings.load_env_file(path)
    out = capsys.readouterr()
    assert "super-secret-value" not in out.out + out.err
    import os

    os.environ.pop("GROQ_API_KEY", None)


def test_the_example_file_lists_names_only():
    from pathlib import Path

    text = (Path(settings.__file__).resolve().parents[2] / ".env.example").read_text("utf-8")
    for name in ("TEST_MODE", "TEST_PROVIDER", "GROQ_API_KEY", "COHERE_API_KEY",
                 "ANTHROPIC_API_KEY"):
        assert name in text
    for line in text.splitlines():
        if line.strip() and not line.startswith("#") and line.split("=")[0].endswith("_KEY"):
            assert line.split("=", 1)[1].strip() == ""


def test_env_is_ignored_by_git():
    from pathlib import Path

    root = Path(settings.__file__).resolve().parents[2]
    assert ".env" in (root / ".gitignore").read_text("utf-8").splitlines()
