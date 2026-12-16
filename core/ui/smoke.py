"""UI 冒烟模式：Day-1 连通性检查（登录态有效 / 目标页可打开 / 关键按钮可点）。

定位与边界（明确写死，防止被误当发版门禁）：
- 冒烟只有 3 条检查，跑的是「环境通不通」，不是「功能对不对」；
- 关键按钮来自选择器注册表（可点条目前 N 个），按钮点不到只记 warning 并在
  汇总里给出数量，只要能点到至少一个就算连通（全点不到才失败）；
- 标准回归仍走完整流水线（侦察 → 生成 → 子集 → 全量），冒烟结果**不作发版
  唯一门禁**——每次运行都会在输出里重申这句话。

凭据/地址/登录态一律环境变量：TEST_BASE_URL / TEST_USERNAME / TEST_PASSWORD /
UI_STORAGE_STATE（生成的脚本同样吃这四个变量，不再硬编码）。
"""

from __future__ import annotations

import os

from core.ui.headed_fixtures import ARTIFACT_BLOCK, SHARED_BLOCK
from core.ui.locator_blocks import LOCATOR_HELPERS
from core.ui.locator_label import LABEL_HELPERS
from core.ui.recon_env import load_login_cfg
from core.ui.script_templates import build_header

SMOKE_NOTE = ("[smoke] 冒烟结果仅作连通性检查，不作发版唯一门禁；"
              "标准回归请走完整流水线（侦察→生成→子集→全量）")

_FUNCS = '''

{note}

def test_01_login_state_valid(page):
    """冒烟①：登录态有效——_goto 落到业务页且没有可见密码框。"""
    _goto(page)
    assert not _pwd_visible(page), (
        "登录态无效：落到业务页后仍出现登录框（当前 %s）" % _cur_url(page))
    assert _has_content(page), "业务页没有渲染出内容（可能白屏）"
    print("[smoke] 登录态有效；本次会话登录次数=%d，复用=%s"
          % (len(_LOGIN_EVENTS), bool(_STORAGE_LOADED)))


def test_02_target_page_open(page):
    """冒烟②：目标页可打开——正文有内容、无 JS 报错即算连通。"""
    _goto(page)
    text = ""
    try:
        text = page.locator("body").inner_text(timeout=5000)
    except Exception as e:                         # noqa: BLE001
        raise AssertionError("目标页取不到正文：%s: %s" % (type(e).__name__, e))
    assert len(text.strip()) > 3, "目标页正文为空（SPA 空壳或接口全挂）"
    print("[smoke] 目标页可打开，正文 %d 字" % len(text.strip()))


def test_03_key_buttons_clickable(page):
    """冒烟③：关键按钮可点——注册表里的可点条目逐个试，能点到即连通。"""
    _goto(page)
    _dismiss_overlays(page)
    names = [str(n) for n in (globals().get("SMOKE_BUTTONS") or [])][:5]
    if not names:
        pytest.skip("选择器注册表没有可点条目（先跑侦察/DOM 扫描再冒烟）")
    clicked, warned = [], []
    for name in names:
        try:
            _click_named(page, name)
            clicked.append(name)
        except Exception as e:                     # noqa: BLE001  点不到只记警告
            warned.append("%s（%s）" % (name, str(e).split("：")[0][:40]))
            _goto(page)                            # 点崩了回主页面继续下一个
    print("%s" % "{note2}")
    print("[smoke] 关键按钮：可点 %d/%d %s" % (len(clicked), len(names), clicked))
    if warned:
        print("[smoke][warning] 点不到（人工复核）：%s" % "；".join(warned))
    assert clicked, "关键按钮一个都点不到：%s" % warned
'''


def smoke_script(base_url: str, project: str = "", buttons: list[str] | None = None,
                 key_buttons: int = 5) -> str:
    """生成独立可跑的冒烟 pytest 文件（自带登录/定位/登录态复用全套辅助）。"""
    body = _FUNCS.format(note=("# " + SMOKE_NOTE), note2=("# " + SMOKE_NOTE))
    consts = ("# 冒烟关键按钮（来源：选择器注册表的可点条目，机器扫描）\n"
              "SMOKE_BUTTONS = %r\n\n" % (list(buttons or [])))
    header = build_header(base_url, "ui_smoke.py", repr(load_login_cfg(project)),
                          LOCATOR_HELPERS + LABEL_HELPERS,
                          SHARED_BLOCK + ARTIFACT_BLOCK + STORAGE_BLOCK)
    return header.replace("{functions}", consts + body)


# STORage 块延迟导入：避免循环 import（storage_state 不依赖本模块，直接引即可）
from core.ui.storage_state import STORAGE_HELPERS as STORAGE_BLOCK  # noqa: E402


def key_buttons(project: str, root: str = "", limit: int = 5) -> list[str]:
    """注册表里 target 的可点条目（按 source 权重排，人工 > recon > scan）。"""
    from core.ui.selector_registry import load
    rank = {"manual": 3, "recon": 2, "scan": 1}
    rows = [e for e in (load(project, root) or {}).values()
            if str(e.get("action")) == "click" and str(e.get("target") or "")]
    rows.sort(key=lambda e: (-rank.get(str(e.get("source")), 0),
                             str(e.get("path") or ""),
                             str(e.get("action") or ""),
                             str(e.get("target") or "")))
    out: list[str] = []
    for e in rows:
        t = str(e.get("target"))
        if t not in out:
            out.append(t)
        if len(out) >= limit:
            break
    return out
