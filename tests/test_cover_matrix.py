"""A~I 查漏测矩阵与写类 teardown 的规则单测。

两条都是 2026-11-12 新加的「漏测/环境恢复」能力，判据必须锁死：
前者判错会给假缺口（浪费人天去补根本不缺的用例），后者判错会删掉别人的
数据（不可逆）。所以这里只测判据，不测跑批。
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core import run_teardown as td                       # noqa: E402
from core.generator import cover_matrix as cm            # noqa: E402


def _case(title: str, steps: str = "", expect: str = "", module: str = "M") -> dict:
    return {"模块": module, "用例标题": title, "测试步骤": steps, "预期结果": expect}


# ---------- A~I 矩阵 ----------

def test_trigger_not_activated_gives_no_gap():
    """纯展示页不触发「数据输入」，不该凭空冒缺 A 的必测项。"""
    rows = cm.audit([_case("【正向】查看首页", "打开首页", "页面标题为「首页」")])
    assert rows[0]["dims"]["A"]["on"] is False
    assert rows[0]["dims"]["A"]["miss"] == []


def test_trigger_activated_without_items_is_gap():
    """有输入框却没有必填/边界校验用例 → A 维必测项全部算缺口。"""
    rows = cm.audit([_case("【正向】新增用户", "在「姓名」输入框输入「张三」", "列表新增一行")])
    d = rows[0]["dims"]["A"]
    assert d["on"] is True
    assert d["miss"], "触发了却一个必测项都没命中，应当有缺口"
    assert "必填为空被拦截" in d["miss"]


def test_full_coverage_has_no_gap():
    """A 维六项都命中时不能报缺口。"""
    text = _case("【异常】新增用户字段校验",
                 "「姓名」输入框不填为空直接保存；超长100字符；格式非法；"
                 "重复名称；下拉选项取值错误",
                 "提示必填；提示长度上限；提示格式错误；提示已存在；选项非法被拒")
    rows = cm.audit([text])
    assert rows[0]["dims"]["A"]["miss"] == []


def test_h_and_i_never_judged():
    """H/I 需要 OpenAPI / 性能 SLA 才能判，永远按未触发处理，不造假缺口。"""
    rows = cm.audit([_case("【正向】接口调用", "打开接口管理", "返回 200")])
    assert rows[0]["dims"]["H"]["on"] is False
    assert rows[0]["dims"]["I"]["on"] is False
    assert cm.summary(rows)["per_dim"]["H"]["miss"] == 0


def test_module_grouping_by_page_menu():
    """同一模块名不同页面要分开统计，否则一个页面覆盖会掩盖另一个页面的缺口。"""
    rows = cm.audit([
        _case("【正向】查列表", "查询", "列表展示", module="A页"),
        _case("【正向】看详情", "打开详情", "详情展示", module="B页"),
    ])
    assert len(rows) == 2
    assert {r["module"] for r in rows} == {"A页", "B页"}


def test_gaps_sorted_by_count():
    """缺口清单按缺项数降序，评审先看最烂的模块。"""
    rows = cm.audit([
        _case("【正向】新增用户", "在「姓名」输入框输入「张三」", "列表新增一行"),
    ])
    gaps = cm.gaps(rows)
    assert gaps
    counts = [len(g[2]) for g in gaps]
    assert counts == sorted(counts, reverse=True)


# ---------- 写类 teardown ----------

def test_stamp_marks_synthetic_value_only():
    """测试数据加标识（可定位才删得掉），真实数据一字不改。"""
    acts = [("fill", "车牌号", "京A12345"), ("fill", "姓名", "张三")]
    out, marks = td.stamp(acts, 1)
    assert marks, "合成车牌应当被打标识"
    assert out[0][2].startswith("京A12345_")
    assert out[1][2] == "张三", "真实姓名不能被改写"


def test_stamp_suffix_keeps_code_format():
    """标识必须兼容编码类字段的格式约束：只允许小写字母/数字/下划线，且长度可控。

    真机踩过：以前用 `-AT1113…` 当后缀，大写字母+连字符直接被「字典类型」的格式
    校验拒掉，新增压根没成功，teardown 却以为自己删过了。
    """
    import re as _re
    out, marks = td.stamp([("fill", "字典类型", "autotest090629")], 3)
    val = out[0][2]
    assert _re.fullmatch(r"[a-z0-9_]+", val), "后缀引入非法字符：%r" % val
    assert len(val) <= td.STAMP_MAX_LEN, "标识把值撑过长度上限：%d" % len(val)
    assert marks == [val]


def test_stamp_unique_per_case():
    """同批多条用例的标识必须互不相同，否则会互删对方的数据。"""
    a, ma = td.stamp([("fill", "车牌号", "京A12345")], 1)
    b, mb = td.stamp([("fill", "车牌号", "京A12345")], 2)
    assert ma and mb and ma[0] != mb[0]


def test_cleanup_no_marks_is_clean():
    """没造数据就不该报脏数据。"""
    ok, detail = td.cleanup("sid-unused", [])
    assert ok is True and detail == ""
