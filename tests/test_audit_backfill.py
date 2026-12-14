# -*- coding: utf-8 -*-
"""audit_backfill 回归闸（R4）：按 audit8 的 D/I 口径补文本，且补不出就不补。

判据侧一律用 audit8_dims._d/_i（审计自己的那把尺子）判分，不使用本模块内部函数，
否则本模块写错了自己也会跟着错。
"""

from __future__ import annotations

import pytest

from core.generator import audit_backfill as ab
from core.generator import audit8_dims, pre_cond, pre_data
from core.ui import menu_tree

ENV = {
    "base_url": "http://10.0.0.9:8080/",
    "accounts": [{"role": "user_001", "note": "测试账号"}],
}
MENU = "系统管理 > 用户管理"


def _rows(account=True, env=True, entry=True, data=True) -> str:
    rows = []
    if account:
        rows.append("1. 账号与角色：user_001，需具备「用户管理」的访问权限。")
    if data:
        rows.append("2. 数据起始状态：已存在 车牌号 = 云F03786D 的记录。")
    if env:
        rows.append("3. 环境与版本：http://10.0.0.9:8080/，浏览器 Chrome 最新版。")
    if entry:
        rows.append(f"4. 入口路径：登录后经菜单「{MENU}」进入「用户管理」页。")
    return "\n".join(rows)


def _case(title, pre, step="1. 打开用户管理页。", note=""):
    return {"用例编号": title[:4], "用例标题": title, "模块": "用户管理",
            "页面菜单": MENU, "前置条件": pre, "测试步骤": step,
            "预期结果": "1. 页面正常展示。", "备注": note}


def _fixtures(monkeypatch, env=None):
    """把项目配置与真机菜单树换成固定事实（不读 data/projects 的真实资产）。"""
    cfg = env if env is not None else ENV

    def _cfg(_project, name):
        return cfg if name == "env_profile.json" else {}

    monkeypatch.setattr(pre_cond, "_cfg", _cfg)
    monkeypatch.setattr(pre_data, "_cfg", lambda _p, _n: {})
    monkeypatch.setattr(menu_tree, "paths", lambda _p: [("用户管理", MENU)])
    monkeypatch.setattr(menu_tree, "path_of",
                        lambda _p, m: MENU if m == "用户管理" else "")


CASES = [
    _case("缺账号", _rows(account=False)),
    _case("缺环境", _rows(env=False)),
    _case("缺入口", _rows(entry=False)),
    _case("写型无清理", _rows(), step="1. 点击【新增】按钮。2. 填写表单并提交。"),
    _case("已齐全", _rows(), step="1. 打开列表页。", note="执行完毕后清理现场数据。"),
]


def test_backfill_fills_only_what_has_evidence(monkeypatch):
    _fixtures(monkeypatch)
    assert audit8_dims._d(CASES)[0] == 1          # 三类各缺一条 → avg=0.6 → 1 分

    out, stat = ab.backfill(CASES, project="假项目")

    # ① 判据分数真的上去了，且没有任何一条被补错
    assert audit8_dims._d(out)[0] == 2
    assert "user_001" in out[0]["前置条件"] and "管理员" not in out[0]["前置条件"]
    assert "10.0.0.9:8080" in out[1]["前置条件"]      # 环境取自项目配置
    assert MENU in out[2]["前置条件"]                 # 入口取自真机菜单
    assert ab._CLEANUP_NOTE in out[3]["备注"]         # 写型用例补同一句清理说明
    assert out[4]["前置条件"] == CASES[4]["前置条件"]  # 已齐全的一字不动
    assert out[4]["备注"] == CASES[4]["备注"]
    # ② 只追加，不改已有行、不动编号
    assert all(str(CASES[i]["前置条件"]).splitlines()[0] in out[i]["前置条件"]
               for i in (0, 1, 2))
    # ③ 编号风格跟原块一致：原块每行都带号就接号，整块无号就不硬加（防"2./3."跳号）
    pre = out[2]["前置条件"].splitlines()
    assert pre[-1].startswith("4. ") and pre[0].startswith("1. ")
    plain = ab._put("业务用户已登录系统并具备查询权限", "账号/角色", "账号与角色：user_001。")
    assert plain.splitlines()[-1] == "账号与角色：user_001。"
    assert stat["D"]["filled"] == 3 and stat["I"]["filled"] == 1
    assert stat["changed"] == 3 + 1
    # ③ 判据 I 维也上去了（写型用例原来 1 条无清理，占比 1/5 > 10% → 0 分）
    assert audit8_dims._i(CASES)[0] == 0
    assert audit8_dims._i(out)[0] == 2


def test_backfill_is_idempotent(monkeypatch):
    _fixtures(monkeypatch)
    once, _ = ab.backfill(CASES, project="假项目")
    twice, stat = ab.backfill(once, project="假项目")
    assert twice == once                     # 再跑一次零变化
    assert stat["changed"] == 0 and stat["D"]["filled"] == 0


def test_no_evidence_no_fill(monkeypatch):
    """项目没登记账号/环境、菜单不在真机里 → 一项都不补，全部计入 skipped。"""
    _fixtures(monkeypatch, env={})
    monkeypatch.setattr(menu_tree, "paths", lambda _p: [])
    monkeypatch.setattr(menu_tree, "path_of", lambda _p, _m: "")
    case = _case("全缺", "", step="")
    case["预期结果"] = ""
    out, stat = ab.backfill([case], project="假项目")
    assert out[0]["前置条件"] == ""            # 宁可空着，不编
    assert stat["D"]["filled"] == 0
    assert stat["D"]["skipped"] == 4          # 四要素全缺且全无出处
    assert {s["elem"] for s in stat["skipped"]} == set(audit8_dims._D_PARTS)
    assert all(s["why"] for s in stat["skipped"])   # 每条跳过的原因都写清楚


def test_empty_steps_do_not_get_data_row(monkeypatch):
    """测试步骤与预期都空 → 不写「数据起始状态」（没有可依据的正文）。"""
    _fixtures(monkeypatch)
    out, stat = ab.backfill([_case("空步骤", "", step="")], project="假项目")
    assert "数据起始状态" not in out[0]["前置条件"]
    assert {"id": "空步骤", "dim": "D", "elem": "数据起始状态",
            "why": "测试步骤与预期为空，无法判断起始数据"} in stat["skipped"]


@pytest.mark.parametrize("pre,expect", [
    ("1. 账号与角色：未登记，需具备「用户管理」的访问权限。\n" + _rows(account=False),
     "user_001"),
    ("", "账号与角色：user_001"),
])
def test_placeholder_gets_replaced_not_duplicated(monkeypatch, pre, expect):
    """写着「未登记」的占位行就地换掉——追加会和占位行自相矛盾（D 维假合规）。"""
    _fixtures(monkeypatch)
    out, _ = ab.backfill([_case("占位", pre)], project="假项目")
    text = out[0]["前置条件"]
    assert expect in text and "未登记" not in text
    assert text.count("账号与角色") == 1


def test_apply_false_only_reports_and_keeps_cases(monkeypatch):
    """主链路契约：apply=False 时只出统计，cases 原对象原样返回（不改内存、不改盘）。"""
    _fixtures(monkeypatch)
    cases = [_case("缺账号", _rows(account=False)), _case("写型", _rows(), step="1. 新增一条用户。")]
    snap = [dict(c) for c in cases]
    out, stat = ab.backfill(cases, project="假项目", apply=False)
    assert out is cases                       # 同一个 list 对象，不是拷贝
    assert cases == snap                      # 逐条相等
    assert stat["D"]["filled"] > 0 and stat["changed"] > 0   # 统计照算


def test_main_chain_does_not_write_back():
    """守卫：主链路与 boundary_fill 都不许再调 persist（否则又是两把尺子写同一列）。"""
    import pathlib
    root = pathlib.Path(__file__).resolve().parents[1]
    for rel in ("web/case_jobs.py", "scripts/boundary_fill.py"):
        src = (root / rel).read_text(encoding="utf-8")
        assert "audit_backfill.persist" not in src, rel
        assert "apply=False" in src, rel


def test_permission_object_prefers_page_menu(monkeypatch):
    """模块按口径是章节标题，权限对象要取页面菜单（2026-12-14 实测 15/17 条写成
    「需具备『（7）状态机（如涉及）』的访问权限」）。"""
    _fixtures(monkeypatch)
    ok, _why = ab._candidates("假项目", {"模块": "（7）状态机（如涉及）", "页面菜单": MENU,
                                       "测试步骤": "1. 打开页面。", "预期结果": "1、列表刷新。"})
    assert "账号/角色" in ok, ok
    assert MENU in ok["账号/角色"] and "状态机" not in ok["账号/角色"]
