# -*- coding: utf-8 -*-
"""question_store 归档口径（M4）：archived 只改状态不删条目，重复导入按 norm_q 去重。"""
import json
import os

from core import store as _store
from web import question_store


def test_archive_keeps_items_and_dedupes(tmp_path, monkeypatch):
    monkeypatch.setattr(_store, "project_dir", lambda p: str(tmp_path / p))
    proj = "自测项目"
    q1 = {"question": "该预期是否成立需产品确认：甲"}
    q2 = {"question": "该预期是否成立需产品确认：乙"}
    question_store.register(proj, [q1, q2], src="t")
    # 不同空白 = 同一个问题
    question_store.register(proj, [{"question": "该预期是否成立 需产品确认：甲"}], src="t")
    assert len(question_store.items(proj)) == 2
    assert question_store.counts(proj)["open"] == 2

    question_store.archive(proj, {question_store.norm_q(q1["question"])}, "旧批次作废")
    c = question_store.counts(proj)
    assert c["archived"] == 1 and c["open"] == 1
    # 归档不删条目，问题文本仍在（编号是稳定锚点之外的可读信息）
    assert len(question_store.items(proj)) == 2
    assert question_store.open_items(proj)[0]["question"].endswith("乙")
    # 落盘可读
    raw = json.load(open(os.path.join(str(tmp_path / proj), "pending_questions.json"),
                         encoding="utf-8"))
    assert {it["status"] for it in raw["items"]} == {"archived", "open"}

    # 已归档的问题重新导入不会复活成 open
    question_store.register(proj, [q1], src="t")
    assert question_store.counts(proj)["open"] == 1
