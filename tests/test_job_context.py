# -*- coding: utf-8 -*-
"""JobContext：显式任务上下文 + 项目级锁；跨线程共享状态，同项目互斥。"""
import contextvars
from concurrent.futures import ThreadPoolExecutor
import threading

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


def test_reused_pool_thread_drops_previous_job_state():
    pool = ThreadPoolExecutor(max_workers=1)
    job1 = tc.begin_job("项目A")
    try:
        def first():
            tc.set_fallback({"project": "项目A", "requirement": "旧需求"})
            tc.pending_box()["cases"] = [{"用例标题": "旧草稿"}]
            return threading.get_ident(), tc.state()

        ident, old_sess = pool.submit(first).result()
        tc.end_job(job1)
        job1 = None
        job2 = tc.begin_job("项目B")
        tc.set_fallback({"project": "项目B", "requirement": "新需求"})

        def second():
            assert threading.get_ident() == ident
            assert tc.pending_box() == {}
            assert tc.ctx_box() == {"project": "项目B", "requirement": "新需求"}
            assert tc.state() is not old_sess
            return tc.state()

        new_sess = pool.submit(second).result()
        assert new_sess is not old_sess
    finally:
        if job1 is not None:
            tc.end_job(job1)
        tc.end_job(tc.current_job())
        pool.shutdown(wait=True)


def test_reused_thread_without_new_job_does_not_see_old_state():
    pool = ThreadPoolExecutor(max_workers=1)
    job = tc.begin_job("项目A")
    try:
        def first():
            tc.set_fallback({"project": "项目A"})
            tc.pending_box()["file"] = "旧草稿.xlsx"
            return threading.get_ident()

        ident = pool.submit(first).result()
        tc.end_job(job)
        job = None

        def after_end():
            assert threading.get_ident() == ident
            assert tc.ctx_box() == {}
            assert tc.pending_box() == {}

        pool.submit(after_end).result()
    finally:
        if job is not None:
            tc.end_job(job)
        pool.shutdown(wait=True)


def test_copied_context_and_parent_drop_old_session():
    job1 = tc.begin_job("项目A")
    try:
        tc.set_fallback({"project": "项目A"})
        tc.pending_box()["cases"] = ["旧草稿"]
        old_sess = tc.state()
        copied = contextvars.copy_context()
    finally:
        tc.end_job(job1)
    job2 = tc.begin_job("项目B")
    try:
        tc.set_fallback({"project": "项目B"})

        def child():
            assert tc.pending_box() == {}
            assert tc.ctx_box() == {"project": "项目B"}
            assert tc.state() is not old_sess

        copied.run(child)
        assert tc.pending_box() == {}
        assert tc.ctx_box() == {"project": "项目B"}
        assert tc.state() is not old_sess
    finally:
        tc.end_job(job2)


def test_end_job_clears_job_state_and_global_fallback():
    job = tc.begin_job("项目A")
    tc.set_fallback({"project": "项目A"})
    job.outline[:] = ["TP-01"]
    job.outline_scope[:] = ["4.1"]
    tc._FALLBACK["stale"] = "旧兜底"
    tc.end_job(job)
    assert job.box == {}
    assert job.outline == []
    assert job.outline_scope == []
    assert tc._FALLBACK == {}


def test_active_job_ignores_global_fallback_and_old_end_is_ignored():
    old = tc.begin_job("项目A")
    old.box["project"] = "项目A"
    tc.end_job(old)
    job = tc.begin_job("项目B")
    try:
        tc._FALLBACK["project"] = "项目A"
        assert tc.ctx_box() == {}
        tc.set_fallback({"project": "项目B"})
        job.outline[:] = ["TP-01"]
        job.outline_scope[:] = ["4.1"]
        tc.end_job(old)
        assert tc.current_job() is job
        assert job.box == {"project": "项目B"}
        assert job.outline == ["TP-01"]
        assert job.outline_scope == ["4.1"]
    finally:
        tc.end_job(job)
    assert job.box == {} and job.outline == [] and job.outline_scope == []


def test_outline_offline_compatibility():
    try:
        wr.reset_outline_scope("离线项目")
        wr.note_outline(["TP-07", "TP-08"])
        assert wr._OUTLINE == ["TP-07", "TP-08"]
        assert wr.read_outline({}) == ["TP-07", "TP-08"]
        assert wr.read_outline({"outline": ["TP-09"]}) == ["TP-09"]
        wr.reset_outline_scope("离线项目")
        assert wr._OUTLINE == []
        assert wr.read_outline({}) == []
    finally:
        wr.reset_outline_scope()
        wr.note_outline([])


def test_active_job_outline_isolated_from_global_and_next_job():
    try:
        wr.note_outline(["TP-OLD"])
        job1 = tc.begin_job("项目A")
        try:
            wr.reset_outline_scope("项目A")
            assert wr._OUTLINE == []
            wr.note_outline(["TP-11"])
            assert wr._OUTLINE == []
            assert job1.outline == ["TP-11"]
            assert wr.read_outline({"outline": ["TP-STALE"]}) == ["TP-11"]
        finally:
            tc.end_job(job1)
        wr._OUTLINE[:] = ["TP-OLD"]
        job2 = tc.begin_job("项目B")
        try:
            assert wr.read_outline({}) == []
            assert wr.read_outline({"outline": ["TP-12"]}) == ["TP-12"]
        finally:
            tc.end_job(job2)
    finally:
        wr.reset_outline_scope()
        wr.note_outline([])
