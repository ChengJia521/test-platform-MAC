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
