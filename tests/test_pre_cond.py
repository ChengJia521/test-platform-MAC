# -*- coding: utf-8 -*-
"""前置条件四要素自愈（`pre_cond`）：缺哪项补哪项，写「未登记」的就地换掉。"""

from __future__ import annotations

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core.generator import pre_cond  # noqa: E402

# ---- 「未登记」必须就地换掉，不能追加成一句话（2026-11-05）-----------------
# 实测 66 条交付稿里 29 条同时写着「1. 账号与角色：未登记」和
# 「补充：账号与角色：user_001…」——同一格里自相矛盾；而 8 维审计因为
# 「最后一行不带负向词」把它判成合规，D 维从 1 分变 2 分（假绿）。

def _pre(*rows: str) -> str:
    return "\n".join(rows)


def test_undetermined_line_is_replaced_not_appended(monkeypatch):
    monkeypatch.setenv("WBP_TEST", "1")
    pre = _pre("1. 账号与角色：未登记，需具备「甲页面」的访问权限。",
               "2. 数据起始状态：本用例所需数据由测试步骤现场构造，不依赖环境既有数据。",
               "3. 环境与版本：未登记。",
               "4. 入口路径：登录后经菜单「甲页面」进入「甲页面」页。")
    out = pre_cond.ensure(pre, "甲页面", "甲页面")
    assert "补充：" not in out, out
    assert out.count("账号与角色") == 1, out


def test_other_rows_are_not_touched_when_one_is_missing(monkeypatch):
    """模型写对了的账号/数据行一个字不动——只补缺的那一项。"""
    pre = _pre("1. 账号与角色：ops01（只读角色）",
               "3. 环境与版本：http://x/ Chrome 最新版",
               "4. 入口路径：登录后经菜单「甲页面」进入「甲页面」页。")
    out = pre_cond.ensure(pre, "甲页面", "甲页面")
    assert "ops01（只读角色）" in out and "http://x/ Chrome 最新版" in out
    assert "数据起始状态" in out


def test_pre_numbers_are_sequential_after_heal():
    """补完项后编号重排 1..N：既不留空洞，也不许撞号（2026-11-06）。

    原先只保证「追加行取已有最大值 +1」，于是模型自己写重号时（实测一条用例
    出现两个「2.」）整格读起来像漏了一项，而四要素齐不齐的审计判它合规——
    「看着齐、读着乱」比缺项更费口舌。
    """
    pre = _pre("1. 账号与角色：ops01（只读角色）",
               "3. 环境与版本：http://x/ Chrome 最新版",
               "4. 入口路径：登录后经菜单「甲页面」进入「甲页面」页。")
    out = pre_cond.ensure(pre, "甲页面", "甲页面")
    nums = [r.split(".")[0] for r in out.splitlines() if r[:1].isdigit()]
    assert nums == ["1", "2", "3", "4"], out


def test_duplicate_numbers_get_renumbered():
    """模型写重号（两个「2.」）时按出现顺序重排，不丢项。"""
    pre = _pre("1. 账号与角色：ops01",
               "2. 数据起始状态：环境已有记录",
               "2. 环境与版本：http://x/ Chrome 最新版",
               "3. 入口路径：登录后经菜单「甲页面」进入「甲页面」页。")
    out = pre_cond.ensure(pre, "甲页面", "甲页面")
    nums = [r.split(".")[0] for r in out.splitlines() if r[:1].isdigit()]
    assert nums == ["1", "2", "3", "4"], out


def test_keyword_from_another_row_does_not_mark_element_present():
    """「数据起始状态：…不依赖**环境**既有数据」不能算「环境与版本」已写。

    只测缺项判定本身（不依赖真实项目配置）：标签行写着「未登记」，就必须进 miss。
    """
    pre = _pre("1. 账号与角色：ops01（只读角色）",
               "2. 数据起始状态：不依赖环境既有数据，现场构造",
               "3. 环境与版本：未登记。",
               "4. 入口路径：登录后经菜单「甲页面」进入「甲页面」页。")
    assert "环境与版本" in pre_cond._missing(pre), pre_cond._missing(pre)
    # 同一句里的「环境」不能把「数据起始状态」也带成已写
    assert "数据起始状态" not in pre_cond._missing(pre)


# ---- 菜单名没出处时不许拿模块名冒充（2026-11-06）---------------------------
# 旧写法 `menu or module` 会把章节短名写进「经菜单「X」」，执行人第一步就找不到
# 入口（实测 11 条）。判据 `fact_refs.menu_refs` 也会把它记成编造。

def test_build_without_menu_does_not_pass_module_off_as_menu(monkeypatch):
    monkeypatch.setattr(pre_cond, "_cfg", lambda *a, **k: {})
    text = pre_cond.build("甲/乙页面", "")
    assert "经菜单「甲/乙页面」" not in text
    assert "菜单名以实测为准" in text


def test_build_with_menu_keeps_menu_form(monkeypatch):
    monkeypatch.setattr(pre_cond, "_cfg", lambda *a, **k: {})
    text = pre_cond.build("甲页面", "甲菜单")
    assert "经菜单「甲菜单」" in text


def test_two_items_on_one_line_get_split():
    """模型把两项写进同一行 → 拆成两行再编号（2026-11-06 实测 12 条）。

    原样留在格子里：「1. 使用 user_001 账号登录平台 2. 该账号具备「甲页面」菜单
    权限」下一行紧接「2. 数据起始状态：…」——两个 2. 且第 1 项里塞了两件事，
    执行人读到「2.」以为进行第二项，其实第一项还没读完。
    """
    pre = _pre("1. 使用 user_001 账号登录平台 2. 该账号具备「甲页面」菜单权限",
               "2. 数据起始状态：环境已有记录",
               "3. 环境与版本：http://x/ Chrome 最新版",
               "4. 入口路径：登录后经菜单「甲页面」进入「甲页面」页。")
    out = pre_cond.ensure(pre, "甲页面", "甲页面")
    rows = out.splitlines()
    assert rows[0] == "1. 使用 user_001 账号登录平台", out
    assert rows[1] == "2. 该账号具备「甲页面」菜单权限", out
    assert [r.split(".")[0] for r in rows if r[:1].isdigit()] == ["1", "2", "3", "4", "5"]


def test_value_with_decimal_is_not_split():
    """「取值 5. 5」这类正常内容不能被当成新的一项切开。"""
    pre = _pre("1. 账号与角色：ops01，阈值取 5. 5 分钟",
               "2. 数据起始状态：环境已有记录",
               "3. 环境与版本：http://x/ Chrome 最新版",
               "4. 入口路径：登录后经菜单「甲页面」进入「甲页面」页。")
    out = pre_cond.ensure(pre, "甲页面", "甲页面")
    assert "5. 5" in out, out
    assert len(out.splitlines()) == 4, out


def test_bracket_note_does_not_make_written_row_missing():
    """括号补充里标了【待确认】不等于这一项没写（2026-12-11 抽样实证）。

    全库 5810 条前置写着「账号与角色：平台运营（…企业/车主侧无账号，相关场景标
    【待确认】），需具备「X」的访问权限」——主体与权限都写清了，只是括号里对某个
    场景留了待确认。整行带负向词就判缺，会把它们全判成缺项，`ensure` 还会再补一行
    重复的账号行。
    """
    pre = _pre("1. 账号与角色：平台运营（企业/车主侧无账号，相关场景标【待确认】），需具备「甲」的访问权限。",
               "2. 数据起始状态：环境已有记录",
               "3. 环境与版本：http://x/ Chrome 最新版",
               "4. 入口路径：登录后经菜单「甲页面」进入「甲页面」页。")
    assert "账号与角色" not in pre_cond._missing(pre)
    # 整行只有免责话术时仍然算缺
    assert "环境与版本" in pre_cond._missing(_pre("1. 环境与版本：未登记。"))


def test_negative_outside_bracket_still_counts_as_missing():
    """「账号与角色：未登记，需具备「X」的访问权限」仍是缺项（2026-12-11）。

    判缺只问「免责话术在不在括号外」。负向词后面跟着一句权限说明不代表这一项写了：
    账号是「未登记」。上一版按「剥括号后剩余字数」判，会把它放过。
    """
    pre = _pre("1. 账号与角色：未登记，需具备「交易对账」的访问权限。",
               "2. 数据起始状态：环境已有记录",
               "3. 环境与版本：http://x/ Chrome 最新版",
               "4. 入口路径：登录后经菜单「甲页面」进入「甲页面」页。")
    assert "账号与角色" in pre_cond._missing(pre)


def test_unauthenticated_scenario_is_not_missing_account():
    """前置要求「没登录」时，缺账号是故意的（2026-12-11 用户确认口径）。"""
    pre = _pre("1. 当前浏览器会话未登录或会话已过期",
               "2. 环境与版本：http://x/ Chrome 最新版",
               "3. 入口路径：登录后经菜单「甲页面」进入「甲页面」页。")
    assert "账号与角色" not in pre_cond._missing(pre)


def test_role_word_counts_as_account():
    """写了角色/管理员/成员/运营端就算账号已写：只写「已登录」才算缺。"""
    assert "账号与角色" not in pre_cond._missing(
        _pre("1. 账号：企业管理员登录", "2. 环境与版本：http://x/ Chrome",
             "3. 入口路径：菜单进入"))
    assert "账号与角色" in pre_cond._missing(
        _pre("1. 已登录并进入「甲页面」", "2. 环境与版本：http://x/ Chrome",
             "3. 入口路径：菜单进入"))


# ---- 账号判据不许写死项目角色名（2026-12-11 独立复核后改）------------------
# 曾经在共享层写死 `管理员|成员|运营端`：本仓真实项目写「平台运营」「user_001」
# 反被判缺账号，而根本不在用的「企业管理员」被判齐全。判据改成「通用词 ∪ 本项目
# 配置里的 accounts」，下面两条一红一绿才是真的成立。

def _pre3(acct_line: str) -> str:
    return _pre(acct_line,
                "2. 环境与版本：http://x/ Chrome 最新版",
                "3. 入口路径：登录后经菜单「甲」进入「甲」页")


def test_own_project_role_counts_as_account(monkeypatch):
    monkeypatch.setattr(pre_cond, "_cfg", lambda *a, **k: {"accounts": [{"role": "平台运营"}]})
    pre_cond.set_project("甲项目")
    try:
        miss = pre_cond._missing(_pre3("1. 平台运营登录后进入「甲」页"))
    finally:
        pre_cond.set_project("")
    assert "账号与角色" not in miss, miss


def test_foreign_role_does_not_count(monkeypatch):
    monkeypatch.setattr(pre_cond, "_cfg", lambda *a, **k: {})
    pre_cond.set_project("乙项目")
    try:
        miss = pre_cond._missing(_pre3("1. 企业管理员登录后进入「甲」页"))
    finally:
        pre_cond.set_project("")
    assert "账号与角色" in miss, miss


def test_permission_object_prefers_page_menu(monkeypatch):
    """模块按生成口径填章节标题（case_prompt.py:237），拿它当权限对象会写成
    『需具备「（7）状态机（如涉及）」的访问权限』——2026-12-14 实测 17 条里 15 条。"""
    monkeypatch.setattr(pre_cond, "_cfg", lambda *a, **k: {})
    text = pre_cond.build("（7）状态机（如涉及）", "运踪授权")
    assert "需具备「运踪授权」" in text, text
    assert "（7）状态机" not in text.split("账号与角色")[1].split("\n")[0], text
