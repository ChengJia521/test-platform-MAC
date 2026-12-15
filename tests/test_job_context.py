# -*- coding: utf-8 -*-
"""JobContext：显式任务上下文 + 项目级锁；跨线程共享状态，同项目互斥。"""
from concurrent.futures import ThreadPoolExecutor

import pytest

from core.agents.case_agent import tools_context as tc
from core.agents.case_agent import write_recover as wr


def test_job_context_shares_box_and_outline_across_threads():
    job = tc.begin_job("项目A")
    try:
        tc.set_fallback({"project": "项目A", "requirement": "需求原文"})
        wr.reset_outline_scope("项目A")
        wr.note_outline(["TP-01", "TP-02"])
        assert wr.read_outline({}) == ["TP-01", "TP-02"]

        def worker():
            box = tc.ctx_box()
            return box.get("project"), box.get("requirement"), wr.read_outline({})

        with ThreadPoolExecutor(max_workers=2) as pool:
            got = list(pool.map(lambda _: worker(), range(2)))
        for project, requirement, outline in got:
            assert project == "项目A"
            assert requirement == "需求原文"
            assert outline[:2] == ["TP-01", "TP-02"]
        assert job.outline[:2] == ["TP-01", "TP-02"]
    finally:
        tc.end_job(job)


def test_project_lock_rejects_second_job_until_end():
    job = tc.begin_job("项目B")
    try:
        with pytest.raises(RuntimeError):
            tc.begin_job("项目B")
        with pytest.raises(RuntimeError):
            tc.begin_job("项目C")
    finally:
        tc.end_job(job)
    job2 = tc.begin_job("项目B")
    tc.end_job(job2)
    assert tc.current_job() is None


def test_reset_outline_scope_clears_job_scope():
    job = tc.begin_job("项目D")
    try:
        job.outline_scope[:] = ["4.1", "4.2"]
        wr.reset_outline_scope("项目D")
        assert job.outline_scope == []
    finally:
        tc.end_job(job)
