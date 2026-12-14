"""项目级跳过规则：声明式「本项目不测」清单，生成期生效。

为什么做这个：某些用例依赖故障注入/第三方接口 mock（如「第三方实时位置接口
报错提示查询失败」），项目决策不做 mock——这类用例应该在**生成期**就带上
`@pytest.mark.skip(reason=...)`，而不是生成完再手工补丁（重新生成会被冲掉）。

配置真源：`data/projects/<项目>/data/skip_rules.json`
    {"rules": [{"match": "接口报错", "reason": "本项目不测第三方接口"}]}

- match 是用例标题的**子串**（不做正则，规则要让人一眼看懂）；
- 命中任意一条 → 该用例整体 skip，reason 用规则里声明的文案；
- 文件缺失 / 配置坏 → 视为无规则，绝不阻断生成。
"""

from __future__ import annotations

import json
import os
import re

__all__ = ["rules_path", "load", "reason_for", "clear_cache", "noauth_reason"]

# 通用「需独立会话」判定（与 core/run_bsk.py 的 _NOAUTH 同口径）：
# 用例的目标态是「未登录/会话过期 → 被踢回登录页」。当前执行用的是**登录态**
# 会话（storage_state 复用），这类用例在同一个会话里**永远不可能通过**——
# 硬跑只会产出必假的失败，把真失败淹掉。如实标 skip 并说明原因。
_NOAUTH_RE = re.compile(r"未登录|未登陆|登出|退出登录|会话过期|登录态失效|跳转登录")


def noauth_reason(title: str, body: str = "", exp: str = "") -> str:
    """目标态要求未登录态 → 返回 skip 原因；否则空串。"""
    text = "%s %s %s" % (title or "", body or "", exp or "")
    if not _NOAUTH_RE.search(text):
        return ""
    return ("需独立会话：目标态是未登录/会话过期后跳转登录页，当前执行用登录态会话，"
            "本会话内无法验证（请以独立浏览器会话执行，或换独立上下文重跑）")

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_CACHE: dict[str, list[dict]] = {}


def rules_path(project: str) -> str:
    """配置路径：config/ 优先，遗留 data/ 位置兜底（core/project_config.py）。"""
    from core import project_config as _pc

    got = _pc.path(project, "skip_rules.json", scope="project")
    if got:
        return got
    safe = re.sub(r"[\\/:*?\"<>|]", "-", str(project or "").strip()) or "未命名"
    from core import project_config
    return os.path.join(project_config.project_dir(safe), "data", "skip_rules.json")


def clear_cache() -> None:
    """测试钩子：项目目录可能被用例动态创建/删除，缓存必须能清。"""
    _CACHE.clear()


def load(project: str) -> list[dict]:
    """读规则（带进程内缓存）；缺失/坏文件 → []。"""
    p = rules_path(project)
    cached = _CACHE.get(p)
    if cached is not None:
        return cached
    rules: list[dict] = []
    if os.path.isfile(p):
        try:
            with open(p, encoding="utf-8") as fh:
                data = json.load(fh)
            for r in data.get("rules") or []:
                if isinstance(r, dict) and str(r.get("match") or "").strip():
                    rules.append({"match": str(r["match"]).strip(),
                                  "reason": str(r.get("reason") or "项目声明跳过")})
        except Exception:                # noqa: BLE001 规则坏不当阻断
            rules = []
    _CACHE[p] = rules
    return rules


def reason_for(title: str, project: str) -> str:
    """标题命中任一规则 → 返回 reason；否则空串。"""
    t = str(title or "")
    for r in load(project):
        if r["match"] in t:
            return r["reason"]
    return ""
