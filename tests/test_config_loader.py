"""config_loader 测试。"""
import pytest

from config_loader import load_settings, DEFAULT_CONFIG_PATH


def test_load_default_settings():
    s = load_settings()
    assert isinstance(s, dict)
    assert "data" in s
    assert s["data"]["source"] == "tushare"


def test_load_custom_path(tmp_path):
    p = tmp_path / "cfg.yaml"
    p.write_text("data:\n  source: sina\n", encoding="utf-8")
    s = load_settings(str(p))
    assert s["data"]["source"] == "sina"


def test_missing_file_raises():
    with pytest.raises(FileNotFoundError):
        load_settings("/nonexistent/path/xxx.yaml")


def test_empty_file_returns_empty(tmp_path):
    p = tmp_path / "empty.yaml"
    p.write_text("", encoding="utf-8")
    assert load_settings(str(p)) == {}


def test_default_path_points_to_repo_config():
    assert DEFAULT_CONFIG_PATH.endswith("config/settings.yaml")


def test_secrets_deep_merged(tmp_path):
    (tmp_path / "settings.yaml").write_text(
        "data:\n  source: tushare\n  request_sleep: 0.3\n", encoding="utf-8"
    )
    (tmp_path / "secrets.yaml").write_text(
        "data:\n  tushare_token: secret-abc\n", encoding="utf-8"
    )
    s = load_settings(str(tmp_path / "settings.yaml"))
    # secrets 补充 token，且不破坏原有字段
    assert s["data"]["tushare_token"] == "secret-abc"
    assert s["data"]["source"] == "tushare"
    assert s["data"]["request_sleep"] == 0.3


def test_secrets_skipped_when_disabled(tmp_path):
    (tmp_path / "settings.yaml").write_text("data:\n  source: tushare\n", encoding="utf-8")
    (tmp_path / "secrets.yaml").write_text("data:\n  tushare_token: x\n", encoding="utf-8")
    s = load_settings(str(tmp_path / "settings.yaml"), with_secrets=False)
    assert "tushare_token" not in s["data"]
