"""分批并发生成的「部分失败」判定（2026-12-03 评审第 5 条）。

异常块与「成功但 0 条」块都必须进 missing_units，且不能被当成全灭 end_reason=error
——否则 4 块里 1 块失败时页面报 done，用户拿着少模块的稿子以为生成完成。
"""


def _chunk(text: str, unit: str, part: int = 1, parts: int = 1) -> dict:
    return {"text": text, "unit": unit, "part": part, "parts": parts}


def test_partial_units_collected(monkeypatch):
    from core.agents.case_agent import graph
    from web import case_jobs

    def fake_run(text, **_kw):
        if "bad" in text:
            raise RuntimeError("单块崩了")
        return {"cases": [] if "empty" in text else [{"用例标题": f"{text}用例"}],
                "file": "", "timings": [], "llm_elapsed": 0.0,
                "end_reason": "normal", "quality": None}

    monkeypatch.setattr(graph, "run", fake_run)
    chunks = [_chunk("good1", "功能A"),
              _chunk("bad2", "功能B"),
              _chunk("empty3", "功能C", part=1, parts=2)]
    out = case_jobs._run_batches("j-partial", chunks, "proj", "ui", "", "", "", "")

    assert out["end_reason"] != "error"      # 不是全灭（成功块带回 normal）
    assert [m["unit"] for m in out["missing_units"]] == ["功能B", "功能C"]
    assert [m["why"] for m in out["missing_units"]] == ["失败", "未产出 0 条"]
    assert out["count"] == 1
    # 页面与日志共用的文案：块序要带上，否则同单元多块看不出漏了哪块。
    assert case_jobs._missing_text(out["missing_units"]) == "功能B、功能C（1of2）"


def test_all_failed_is_error(monkeypatch):
    from core.agents.case_agent import graph
    from web import case_jobs

    def boom(**_kw):
        raise RuntimeError("全崩")

    monkeypatch.setattr(graph, "run", boom)
    out = case_jobs._run_batches("j-allfail", [_chunk("a", "功能A"),
                                              _chunk("b", "功能B")],
                                "proj", "ui", "", "", "", "")
    assert out["end_reason"] == "error" and out["count"] == 0


def test_work_marks_partial_and_attaches_audit(monkeypatch):
    """接线验证：_work 真的把 partial 写进 job，并带上交付结论/覆盖/回炉后的质量门。

    只 stub 模型与三个后置钩子（它们默认会调用模型/写 xlsx），其余走真链路：
    _run_batches → 补层 → 自检 → _finish。
    """
    from core.agents.case_agent import graph
    from core.generator import batch_split
    from web import case_jobs, job_store

    chunks = [dict(text="登录页账号密码登录，错误提示「用户名或密码错误」",
                   unit="登录", part=1, parts=1),
              dict(text="订单列表按状态查询", unit="订单", part=1, parts=1)]
    monkeypatch.setattr(batch_split, "scope_for_generation", lambda r: r)
    monkeypatch.setattr(batch_split, "split_units", lambda *a, **k: chunks)

    def fake_run(text, **_kw):
        if "订单" in text:
            raise RuntimeError("这一块崩了")
        return {"cases": [{"用例标题": "登录失败提示正确",
                           "测试步骤": "1、输入错误密码\n2、点击【登录】",
                           "预期结果": "1、提示「用户名或密码错误」，停留在登录页",
                           "前置条件": "1、已打开登录页", "优先级": "P1",
                           "模块": "登录"}],
                "file": "", "timings": [], "llm_elapsed": 0.0,
                "end_reason": "normal", "quality": None}

    monkeypatch.setattr(graph, "run", fake_run)
    for hook in ("_maybe_deliver_v32", "_maybe_chain", "_maybe_repair_quality"):
        monkeypatch.setattr(case_jobs, hook, lambda *a, **k: None)

    job_store._new_job("j-work", project="演示项目", kind="ui", cases=[])
    case_jobs._work("j-work", "## 一、登录\n账号密码登录\n## 二、订单\n按状态查询",
                    "演示项目", "ui")
    job = job_store.get("j-work")

    assert job["status"] == "partial", job["status"]
    assert [m["unit"] for m in job["missing_units"]] == ["订单"]
    assert job["count"] >= 1
    assert any(c.get("用例标题") == "登录失败提示正确" for c in job["cases"])
    assert job["audit"]["summary"].startswith("结论："), job["audit"]
    assert "covered_points" in job["coverage"]
    assert any("[补层账本]" in s for s in job["steps"]), job["steps"]
    assert any("部分失败" in s for s in job["steps"])


def test_resnap_selfcheck_after_backfill_and_repair(monkeypatch, tmp_path):
    """回灌/返修改过文本之后必须重拍派生页，否则自检页里的 D/I 分是旧的。

    只钉接线：真重拍逻辑由 tests/test_selfcheck_consistency.py 覆盖。
    """
    from scripts import refresh_selfcheck
    from web import case_quality_pipeline as pipe

    xlsx = tmp_path / "交付.xlsx"
    xlsx.write_bytes(b"x")                      # 只需要存在
    calls, steps = [], []
    log = lambda jid, ss: steps.extend(ss)      # noqa: E731
    monkeypatch.setattr(refresh_selfcheck, "refresh_derived",
                        lambda p, proj="", req="", scope=None: (
                            calls.append((p, proj, req, scope)) or {"ok": True}))

    pipe._resnap("jid", {"file": str(xlsx)}, "商用大数据", "需求原文", log)
    assert calls == [(str(xlsx), "商用大数据", "需求原文", None)]
    # 生成期带了章节范围就透传：覆盖分母必须按本次范围算
    pipe._resnap("jid", {"file": str(xlsx), "scope_keys": ["1.1"]},
                 "P", "R", log)
    assert calls[-1][3] == ["1.1"]
    assert any("自检页重拍" in s for s in steps)

    # 没有文件就不硬拍（空路径 / 已被删掉的稿）
    calls.clear()
    pipe._resnap("jid", {"file": ""}, "P", "R", log)
    pipe._resnap("jid", {"file": str(tmp_path / "没这文件.xlsx")}, "P", "R", log)
    assert calls == []


def test_resnap_selfcheck_failure_keeps_chain_alive(monkeypatch, tmp_path):
    """重拍失败只记日志，不能把一次成功的生成判成 error。"""
    from scripts import refresh_selfcheck
    from web import case_quality_pipeline as pipe

    xlsx = tmp_path / "交付.xlsx"
    xlsx.write_bytes(b"x")
    steps = []
    log = lambda jid, ss: steps.extend(ss)      # noqa: E731

    def boom(*_a, **_k):
        raise RuntimeError("派生页炸了")

    monkeypatch.setattr(refresh_selfcheck, "refresh_derived", boom)
    pipe._resnap("jid", {"file": str(xlsx)}, "P", "R", log)
    assert any("跳过" in s for s in steps)
