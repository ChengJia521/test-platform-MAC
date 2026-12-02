import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.generator import trace_units as tu

UNITS = [{"key": "3.1.1", "name": "条件查询"}, {"key": "3.1.2", "name": "船舶查询"}]
MODS = {"车辆实时位置查询": ["UI-001", "UI-002"]}
TEXTS = {"3.1.1": "车牌号 车牌颜色 查询", "3.1.2": "船舶检索 船名"}
CASES = {"车辆实时位置查询": "车牌号 车牌颜色 查询实时位置"}
CASES_RAW = [{"模块": "车辆实时位置查询", "备注": "需求依据 3.1.1.1.1 表1"}]


def test_cited_chapters_reads_remark_numbers():
    assert tu.cited_chapters(CASES_RAW) == {"3.1.1.1.1"}


def test_cited_unit_without_cases_says_mismatch():
    rows = {r[0]: r for r in tu.build_rows(UNITS, MODS, TEXTS, CASES, {"3.1.2"})}
    assert "引用了本单元章节 3.1.2" in rows["3.1.2"][5], rows["3.1.2"]


def test_uncited_unit_says_not_in_batch():
    rows = {r[0]: r for r in tu.build_rows(UNITS, MODS, TEXTS, CASES, set())}
    assert "本批未生成该单元" in rows["3.1.2"][5], rows["3.1.2"]
