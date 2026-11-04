"""证据升档（`scripts/audit_assertion_evidence.py --upgrade`）。

补侦察之后，老证据要能跟着变强——否则「28 条弱证据」会永远躺在那儿，等于
侦察白跑。守两条边界：**只升不降**、**不碰人工说明**（`note` 里是人写的判断，
任何规则结果都没资格盖掉它）。
"""

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

from core.ui import assertion_evidence_infer as inf    # noqa: E402
from core.ui import page_evidence as pe                # noqa: E402
from core.ui import selector_map as sm                  # noqa: E402
from core.ui import state_snapshot as ss                # noqa: E402
import audit_assertion_evidence as aud                  # noqa: E402

AFTER = '<div class="nav">导航栏</div>\n<td>结果区新增</td>'


class _Page:
    def __init__(self, html=AFTER):
        self.html = html

    def content(self):
        return self.html


@pytest.fixture()
def env(tmp_path, monkeypatch):
    """建一套最小环境：一份断言缓存 + 一份静态快照（不含要验的文案）。"""
    kb = tmp_path / "kb"
    sel = kb / "selectors" / "P"
    sel.mkdir(parents=True)
    (sel / "page1.html").write_text("<div>导航栏</div>", encoding="utf-8")
    rows = {
        "要升档的": {"code": 'expect(page.get_by_text("结果区新增")).to_be_visible()',
                     "kind": "llm", "evidence": "text_unverified#结果区新增"},
        "人工说明的": {"code": 'expect(page.get_by_text("导航栏")).to_be_visible()',
                       "kind": "llm", "evidence": "run 1029 快照：标题是 X 不是 Y"},
    }
    store = tmp_path / "assertions"
    store.mkdir()
    (store / "P.json").write_text(json.dumps({"rows": rows}, ensure_ascii=False),
                                  encoding="utf-8")
    monkeypatch.setattr(aud, "ROOT", str(store))
    monkeypatch.setattr(inf, "_ROOT", str(kb))
    monkeypatch.setattr(pe, "ROOT", str(sel))
    monkeypatch.setattr(sm, "MAP_ROOT", str(kb / "selectors"))   # 根目录，别指到项目子目录
    _clear()
    yield store, kb
    _clear()


def _clear():
    for fn in (inf._snap_files, inf._map_names, inf._map_norm, pe._text_of):
        fn.cache_clear()


def _rows(store: Path) -> dict:
    return json.loads((store / "P.json").read_text(encoding="utf-8"))["rows"]


def test_without_new_snapshot_nothing_upgrades(env):
    st = aud.audit("P", upgrade=True)
    assert st["upgraded"] == 0
    assert _rows(env[0])["要升档的"]["evidence"] == "text_unverified#结果区新增"


def test_new_snapshot_upgrades_weak_evidence(env):
    """查询后快照出现 → 同一条断言从「查无此词」变「页面实抓」。"""
    store, kb = env
    ss.save(_Page(), "P", "/page1")
    _clear()
    st = aud.audit("P", upgrade=True, apply=True)
    assert st["upgraded"] == 1
    assert _rows(store)["要升档的"]["evidence"] == \
        "snapshot_after#page1.probe.html#结果区新增"


def test_upgrade_never_touches_handwritten_notes(env):
    """人工说明是判断依据，不能被规则结果盖掉——它本来就不在可升档前缀里。"""
    store, kb = env
    ss.save(_Page(), "P", "/page1")
    _clear()
    aud.audit("P", upgrade=True, apply=True)
    assert _rows(store)["人工说明的"]["evidence"].startswith("run 1029")


def test_dry_run_does_not_write(env):
    store, kb = env
    ss.save(_Page(), "P", "/page1")
    _clear()
    st = aud.audit("P", upgrade=True, apply=False)
    assert st["upgraded"] == 1                    # 报告里看得到
    assert _rows(store)["要升档的"]["evidence"].startswith("text_unverified")   # 但没落盘


def test_meta_records_upgrade(env):
    store, kb = env
    ss.save(_Page(), "P", "/page1")
    _clear()
    aud.audit("P", upgrade=True, apply=True)
    meta = json.loads((store / "P.json").read_text(encoding="utf-8"))["_meta"]
    assert meta["evidence_backfill"]["upgraded"] == 1
