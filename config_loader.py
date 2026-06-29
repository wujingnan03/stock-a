"""配置加载：读取 config/settings.yaml，供各层统一使用。

只负责把 YAML 读成 dict，不做业务校验（阈值的语义校验放在使用处）。
默认从项目根目录的 config/settings.yaml 读取，可显式传 path 覆盖（便于测试）。

敏感凭据（如 tushare token）放在同目录的 secrets.yaml（已 gitignore，不入库），
加载时会深合并到主配置之上：secrets.yaml 的字段覆盖/补充 settings.yaml。
"""
from __future__ import annotations

import os
from functools import lru_cache
from typing import Any

import yaml

# 项目根目录（本文件所在目录）
PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
DEFAULT_CONFIG_PATH = os.path.join(PROJECT_ROOT, "config", "settings.yaml")
SECRETS_FILENAME = "secrets.yaml"


def _deep_merge(base: dict, override: dict) -> dict:
    """把 override 深合并进 base（就地修改并返回 base）。"""
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _deep_merge(base[key], value)
        else:
            base[key] = value
    return base


def load_settings(path: str | None = None, *, with_secrets: bool = True) -> dict[str, Any]:
    """读取配置文件并返回 dict。

    path 为 None 时读取默认 config/settings.yaml。文件不存在抛 FileNotFoundError，
    内容为空时返回空 dict。
    with_secrets=True 时，若配置文件同目录存在 secrets.yaml，则深合并其内容（用于 token 等）。
    """
    cfg_path = path or DEFAULT_CONFIG_PATH
    if not os.path.exists(cfg_path):
        raise FileNotFoundError(f"配置文件不存在: {cfg_path}")
    with open(cfg_path, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    if with_secrets:
        secrets_path = os.path.join(os.path.dirname(os.path.abspath(cfg_path)), SECRETS_FILENAME)
        if os.path.exists(secrets_path):
            with open(secrets_path, "r", encoding="utf-8") as f:
                secrets = yaml.safe_load(f) or {}
            data = _deep_merge(data, secrets)
    return data


@lru_cache(maxsize=1)
def get_settings() -> dict[str, Any]:
    """带缓存的默认配置读取（避免重复 IO）。测试请直接用 load_settings(path)。"""
    return load_settings()
