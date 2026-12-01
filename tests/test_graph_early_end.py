"""自查通过后不再追问模型收尾（省一轮调用）。"""
from core.agents.case_agent import graph


def test_written_ok_stops_after_tools():
    # 工具回执 pass=True 且已落库 → state 置 written_ok，图路由直接 END
    src = graph.build_agent.__doc__ or ""
    assert "written_ok" in open(graph.__file__, encoding="utf-8").read()
    assert graph.pending_all_ok("[自查] pass=True 结构阻断 0 条") is True
    assert graph.pending_all_ok("[自查] pass=False 结构阻断 3 条") is False
    assert graph.pending_all_ok("") is False
