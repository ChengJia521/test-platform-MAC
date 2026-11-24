# -*- coding: utf-8 -*-
"""项目根定位（test-platform 适配版）。

上游作者的项目根由 skill 位于 `<project>/.claude/skills/api-test-e10/` 推导，
并要求根下存在 `E10自动化` 目录。本项目的结构不同：

    test-platform/
    ├── skills/api-test-e10/          <- 本 skill
    ├── core/
    └── data/projects/<项目>/scripts/api/   <- 生成的接口脚本

因此这里改为：项目根 = test-platform 根，被测接口脚本目录由调用方显式传入。
"""

import os
from typing import Callable, Optional

# skill 根：.../test-platform/skills/api-test-e10
SKILL_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# 平台根：往上一级
PLATFORM_ROOT = os.path.normpath(os.path.join(SKILL_ROOT, "..", ".."))

CONFIG_FILENAME = "config.json"
DEFAULT_CONFIG_PATH = os.path.join(SKILL_ROOT, CONFIG_FILENAME)

LogFn = Optional[Callable[[str], None]]


def _noop(_msg: str) -> None:
    pass


def resolve_project_root(on_warn: LogFn = None, on_info: LogFn = None) -> Optional[str]:
    """返回平台根目录（test-platform/）。"""
    info = on_info or _noop
    info(f"使用平台根 {PLATFORM_ROOT}")
    return PLATFORM_ROOT


def get_temp_dir(on_warn: LogFn = None, on_info: LogFn = None) -> Optional[str]:
    """运行时产物目录：<平台根>/data/api_test_temp/"""
    root = resolve_project_root(on_warn=on_warn, on_info=on_info)
    if not root:
        return None
    temp = os.path.join(root, "data", "api_test_temp")
    os.makedirs(temp, exist_ok=True)
    return temp
