from argparse import Namespace
from pathlib import Path

from clipforge.cli import _configure_workspace_environment


def test_config_relative_credentials_resolve_to_workspace(tmp_path, monkeypatch):
    workspace = tmp_path / "clipforge project"
    workspace.mkdir()
    (workspace / "automation.json").write_text("{}", encoding="utf-8")
    (workspace / ".env").write_text(
        "YOUTUBE_API_KEY=some-test-key\n"
        "YOUTUBE_TOKEN_FILE=secrets/youtube.json\n"
        "INSTAGRAM_TOKEN_FILE=secrets/instagram.json\n",
        encoding="utf-8",
    )
    outside = tmp_path / "outside"
    outside.mkdir()
    monkeypatch.chdir(outside)
    for key in ("YOUTUBE_API_KEY", "YOUTUBE_TOKEN_FILE", "INSTAGRAM_TOKEN_FILE", "YOUTUBE_CLIENT_SECRETS"):
        monkeypatch.delenv(key, raising=False)
    _configure_workspace_environment(Namespace(config=workspace / "automation.json"))
    assert __import__("os").environ["YOUTUBE_API_KEY"] == "some-test-key"
    assert Path(__import__("os").environ["YOUTUBE_TOKEN_FILE"]) == workspace / "secrets/youtube.json"
    assert Path(__import__("os").environ["INSTAGRAM_TOKEN_FILE"]) == workspace / "secrets/instagram.json"
    assert Path(__import__("os").environ["YOUTUBE_CLIENT_SECRETS"]) == workspace / "client_secrets.json"


def test_explicit_absolute_token_path_is_preserved(tmp_path, monkeypatch):
    workspace = tmp_path / "project"
    workspace.mkdir()
    outside_path = tmp_path / "custom" / "youtube_token.json"
    monkeypatch.setenv("YOUTUBE_TOKEN_FILE", str(outside_path))
    monkeypatch.delenv("INSTAGRAM_TOKEN_FILE", raising=False)
    monkeypatch.delenv("YOUTUBE_CLIENT_SECRETS", raising=False)
    _configure_workspace_environment(Namespace(config=workspace / "automation.json"))
    assert Path(__import__("os").environ["YOUTUBE_TOKEN_FILE"]) == outside_path
