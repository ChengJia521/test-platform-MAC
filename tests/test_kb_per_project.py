# -*- coding: utf-8 -*-
"""知识库「按项目分文件」改造的回归测试。

覆盖任务要求的四件事：
  a) 项目隔离      —— A 项目读不到 B 项目的数据；
  b) _shared 兜底  —— 项目文件缺失时读通用内容；
  c) 迁移一致性    —— 迁移前后内容不丢（条数/条目逐条对齐）；
  d) 写回路径正确  —— save_kb 落 `<项目>.json`，项目名为空落 `_shared.json`。

外加两条链路的机械闸：6 类资产不许再被直接拼路径访问、写入不会被通用条目污染。
全程 tmp_path，不碰 data/kb 真实资产。
"""

import glob
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import core.store as store  # noqa: E402
from core import kb_store  # noqa: E402
from core.generator import feedback_store as fs  # noqa: E402

KINDS = kb_store.KINDS


@pytest.fixture(autouse=True)
def kb_root(tmp_path, monkeypatch):
    """整棵知识库指到 tmp：`data/kb` 一行都不动。"""
    root = tmp_path / "kb"
    root.mkdir()
    monkeypatch.setattr(kb_store, "KB_DIR", str(root))
    return root


def _sig(x):
    return json.dumps(x, ensure_ascii=False, sort_keys=True)


def _dump(rows):
    return sorted(_sig(r) for r in rows)


# ============================================================ d) 路径约定
@pytest.mark.parametrize("kind", KINDS)
def test_path_follows_project(kind):
    """6 类资产一律 `data/kb/<kind>/<项目>.json`，空项目名 → `_shared.json`。"""
    got = kb_store.path_for(kind, "甲项目")
    assert got.endswith(os.path.join(kind, "甲项目.json")), got
    assert kb_store.path_for(kind, "").endswith(os.path.join(kind, "_shared.json"))
    # 容忍老写法传文件名，避免调用点两套口径
    assert kb_store.path_for(kind + ".json", "甲项目") == got


def test_save_and_load_roundtrip(kb_root):
    """写入走 `<项目>.json`，读回来一模一样；空项目名写 `_shared`。"""
    kb_store.save_kb("review_feedback", "甲项目", [{"title": "甲"}])
    p = kb_root / "review_feedback" / "甲项目.json"
    assert p.is_file()
    assert kb_store.load_kb("review_feedback", "甲项目") == [{"title": "甲"}]

    kb_store.save_kb("review_rules", "", [{"rule": "通用"}])
    assert (kb_root / "review_rules" / "_shared.json").is_file()
    assert kb_store.load_kb("review_rules", "甲项目") == [{"rule": "通用"}]


def test_bad_or_missing_file_never_raises(kb_root):
    """坏 JSON / 类型不符（列表型读成 dict）都当空，不许炸生成链路。"""
    d = kb_root / "review_edits"
    d.mkdir()
    (d / "坏项目.json").write_text("{bad json", encoding="utf-8")
    (d / "类型不符.json").write_text('{"a": 1}', encoding="utf-8")
    assert kb_store.load_kb("review_edits", "坏项目") == []
    assert kb_store.load_merged("review_edits", "类型不符") == []


# ============================================================ a) 项目隔离
def test_project_isolation(kb_root):
    """甲项目的金样例 / 反馈 / 规则，乙项目一条都读不到。"""
    kb_store.save_kb("golden_cases", "甲项目",
                     {"1-甲模块": {"cases": [{"用例标题": "甲的用例"}]}})
    kb_store.save_kb("review_feedback", "甲项目", [{"title": "甲的打回"}])
    kb_store.save_kb("review_rules", "甲项目", [{"rule": "甲的规则"}])

    assert kb_store.load_kb("golden_cases", "甲项目")         # 甲自己有
    assert kb_store.load_kb("golden_cases", "乙项目") == {}    # 乙读不到
    assert kb_store.load_merged("review_feedback", "乙项目") == []
    assert kb_store.load_merged("review_rules", "乙项目") == []


def test_prd_chapters_do_not_leak(**_) -> None:
    """PRD 章节是最容易串味的一类：乙项目绝不能读到甲项目的需求。"""
    kb_store.save_kb("prd_baseline_chapters", "甲项目",
                     {"3.1": {"title": "甲的章节", "text": "甲的正文"}})
    assert kb_store.load_kb("prd_baseline_chapters", "乙项目") == {}
    assert kb_store.load_kb("prd_baseline_chapters", "甲项目")["3.1"]["title"] == "甲的章节"


def test_store_tool_reads_only_current_project(monkeypatch, kb_root):
    """kb_search 的金样例段按项目取：甲项目的历史用例不会出现在乙项目的召回里。"""
    from core.agents.case_agent import tools

    kb_store.save_kb("golden_cases", "甲项目",
                     {"1-甲模块": {"cases": [{"用例标题": "甲专用场景",
                                            "测试步骤": "1、点击甲按钮"}]}})
    monkeypatch.setattr(tools, "_KB_DIR", str(kb_root))
    out = json.loads(tools.kb_search.func("甲专用场景", project="乙项目"))
    assert out["golden_cases"] == []
    out2 = json.loads(tools.kb_search.func("甲专用场景", project="甲项目"))
    assert out2["golden_cases"], out2


# ============================================================ b) _shared 兜底
def test_shared_fallback_and_override(kb_root):
    """项目没有自己的文件 → 读 _shared；有了 → 兜底语义整体替换、叠加语义累加。"""
    kb_store.save_kb("golden_cases", "", {"1-通用": {"cases": [{"用例标题": "通用"}]}})
    kb_store.save_kb("review_rules", "", [{"rule": "通用规则"}])

    # 兜底：项目文件缺失 → 用通用
    assert kb_store.load_kb("golden_cases", "新项目")["1-通用"]
    assert [r["rule"] for r in kb_store.load_merged("review_rules", "新项目")] == ["通用规则"]

    # 项目有了自己的：兜底语义整体替换；叠加语义「项目在前 + 通用追加」
    kb_store.save_kb("golden_cases", "新项目", {"2-专属": {"cases": [{"用例标题": "专属"}]}})
    kb_store.save_kb("review_rules", "新项目", [{"rule": "专属规则"}])
    assert list(kb_store.load_kb("golden_cases", "新项目")) == ["2-专属"]
    merged = [r["rule"] for r in kb_store.load_merged("review_rules", "新项目")]
    assert merged == ["专属规则", "通用规则"]


def test_merged_dedupes_same_item(kb_root):
    """同一份通用条目在两张表里都出现时只出现一次（防止抄来抄去后翻倍）。"""
    item = {"rule": "同一条", "chapter": ""}
    kb_store.save_kb("review_rules", "", [item])
    kb_store.save_kb("review_rules", "甲项目", [item])
    assert [r["rule"] for r in kb_store.load_merged("review_rules", "甲项目")] == ["同一条"]


# ============================================================ 写入不污染通用区
def test_write_does_not_copy_shared_into_project(kb_root):
    """打回反馈写回只动本项目那份：通用条目不会被抄进项目文件（越用越胖）。"""
    kb_store.save_kb("review_feedback", "", [{"title": "通用条目"}])
    fs.add_feedback("甲的反馈", "原因", chapter="3.1", project="甲项目")

    own = kb_store.load_own("review_feedback", "甲项目")
    assert [x["title"] for x in own] == ["甲的反馈"], own
    shared = kb_store.load_own("review_feedback", "")
    assert [x["title"] for x in shared] == ["通用条目"]
    # 读来注入时两条都可见
    assert {x["title"] for x in fs.relevant_feedback(project="甲项目")} >= {"甲的反馈"}


def test_rule_distill_stays_in_project(kb_root):
    """蒸馏出的规则落在触发它的项目里，不写进 _shared。"""
    for i in range(3):
        fs.add_feedback(f"用例{i}", "前端会 trim", chapter="3.1", project="甲项目")
    assert kb_store.load_own("review_rules", "甲项目"), "应在本项目里蒸馏出规则"
    assert kb_store.load_own("review_rules", "") == []


# ============================================================ c) 迁移一致性
def test_migration_keeps_every_item(tmp_path, monkeypatch, kb_root):
    """迁移脚本：条目一条不丢，归属按项目语料判定，判不出的进 _shared 并带 _note。"""
    from scripts import migrate_kb_per_project as mig

    # 两个项目，各给一批独家词当语料（不写死任何真实项目名/业务词）
    projects = tmp_path / "projects"
    for name, words in (("甲项目", "甲式登录 甲式导出 甲式校验 甲式查询"),
                        ("乙项目", "乙式建单 乙式审核 乙式归档 乙式对账")):
        d = projects / name / "cases"
        d.mkdir(parents=True)
        (d / "用例.md").write_text(words * 20, encoding="utf-8")
    monkeypatch.setattr(store, "PROJECTS_DIR", str(projects))

    rules = [{"rule": "甲式登录与甲式校验要先判空再提交", "chapter": "1"},
             {"rule": "乙式建单与乙式审核要校验重复", "chapter": "2"},
             {"rule": "任何项目都应覆盖异常分支", "chapter": ""}]
    golden = {"1-甲式登录甲式导出": {"cases": [{"用例标题": "甲式登录甲式校验串"}]},
              "2-乙式建单乙式审核": {"cases": [{"用例标题": "乙式建单乙式审核串"}]}}
    kb_store.save_kb("review_rules", "", rules)            # 迁移前：全局单文件
    kb_store.save_kb("golden_cases", "", golden)

    corpus, common = mig.build_corpus()
    assert set(corpus) == {"甲项目", "乙项目"}

    per, _detail = mig.group_kind("review_rules", rules, corpus, common)
    got = {p: [r["rule"] for r in rows] for p, rows in per.items()}
    assert "甲式登录与甲式校验要先判空再提交" in got["甲项目"]
    assert "乙式建单与乙式审核要校验重复" in got["乙项目"]
    unassigned = [r for r in per[""] if "任何项目" in r["rule"]]
    assert unassigned and unassigned[0]["_note"] == mig.NOTE

    # 内容一致性：拆开后的并集 == 原来的全部条目（只是多了 _note 这一键）
    flat = [dict(r) for rows in per.values() for r in rows]
    for r in flat:
        r.pop("_note", None)
    assert _dump(flat) == _dump(rules)

    per_g, _ = mig.group_kind("golden_cases", golden, corpus, common)
    assert list(per_g["甲项目"]) == ["1-甲式登录甲式导出"]
    assert list(per_g["乙项目"]) == ["2-乙式建单乙式审核"]


def test_migration_report_written(tmp_path, monkeypatch, kb_root):
    """迁移脚本把报告写到 docs/archive/，不落在 data/kb 里；空跑不覆盖正式报告。"""
    from scripts import migrate_kb_per_project as mig

    monkeypatch.setattr(mig, "ROOT", str(tmp_path))
    kb_store.save_kb("review_rules", "", [{"rule": "通用规则"}])
    monkeypatch.setattr(store, "PROJECTS_DIR", str(tmp_path / "projects"))
    formal = tmp_path / "docs" / "archive" / "kb_migration_report.md"
    formal.parent.mkdir(parents=True, exist_ok=True)
    formal.write_text("已落盘的正式报告", encoding="utf-8")

    monkeypatch.setattr(sys, "argv", ["migrate", "--dry-run"])
    mig.main()

    dry = tmp_path / "docs" / "archive" / "kb_migration_report.dryrun.md"
    assert dry.is_file() and "review_rules" in dry.read_text(encoding="utf-8")
    assert formal.read_text(encoding="utf-8") == "已落盘的正式报告"   # 空跑不许覆盖
    assert not list((kb_root).glob("*.md"))


# ============================================================ 旧路径不许复活
def test_no_direct_flat_path_outside_kb_store():
    """6 类资产不许再被直接拼路径：入口只有 `core/kb_store.py`（迁移脚本除外）。

    这条是防回退闸：将来谁图省事写回 `data/kb/golden_cases.json`，全局单文件
    就又长出来了，项目隔离白做。
    """
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    allow = {"core/kb_store.py", "scripts/migrate_kb_per_project.py"}
    offenders = []
    for sub in ("core", "web", "scripts"):
        for p in glob.glob(os.path.join(root, sub, "**", "*.py"), recursive=True):
            rel = os.path.relpath(p, root).replace("\\", "/")
            if rel in allow or "/archive/" in "/" + rel:
                continue
            with open(p, encoding="utf-8", errors="ignore") as fh:
                src = fh.read()
            for kind in KINDS:
                if kind + ".json" in src:
                    offenders.append("%s → %s.json" % (rel, kind))
    assert not offenders, "这些地方还在直接读写全局单文件：%s" % offenders
