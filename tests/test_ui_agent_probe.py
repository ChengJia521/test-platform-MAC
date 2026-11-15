"""P2 agent 补洞探针的守门测试。

只守两件事（都是会出安全事故/静默错误的地方）：
1. 硬过滤：幻觉目标、提交类词、hover/click 之外的动作必须丢；文案不在清单
   的步执行但不冒领（phrase 清空）；
2. 闭环：probe_page_agent 采到的文案进 `state_facts` 后，pending_phrases
   里同一句必须消失（否则补了个寂寞）。

LLM 用 monkeypatch 替身，测试不联网。
"""

import pytest

from core.ui import state_agent_probe as ap
from core.ui import state_facts as sf

CLICKS = ["详情", "批量查询", "历史轨迹", "删除"]
HOVERS = ["定位时间", "经纬度"]
PHRASES = ["该车辆当前离线", "定位时间不得早于经度"]


def test_filter_rejects_hallucination_and_forbidden():
    plan = [
        {"phrase": PHRASES[0], "action": "click", "target": "详情", "why": "详情弹窗"},
        {"phrase": PHRASES[1], "action": "hover", "target": "定位时间", "why": "tooltip"},
        {"phrase": "别的", "action": "click", "target": "不存在的按钮", "why": "幻觉"},
        {"phrase": PHRASES[0], "action": "click", "target": "删除", "why": "提交词"},
        {"phrase": PHRASES[0], "action": "fill", "target": "详情", "why": "越权动作"},
        {"phrase": "清单外文案", "action": "click", "target": "历史轨迹", "why": "顺手"},
    ]
    out = ap.filter_plan(plan, CLICKS, HOVERS, PHRASES)
    assert [s["target"] for s in out] == ["详情", "定位时间", "历史轨迹"]
    assert out[-1]["phrase"] == ""                 # 清单外：执行但不冒领
    assert "删除" not in [s["target"] for s in out]


def test_filter_dedupes_same_target():
    """真机回归：模型对多条文案全押同一个按钮，不能连点 5 次。"""
    plan = [{"phrase": p, "action": "click", "target": "查询"} for p in PHRASES * 3]
    out = ap.filter_plan(plan, CLICKS + ["查询"], HOVERS, PHRASES)
    assert len(out) == 1


def test_ui_feedback_not_evidence():
    """展开/收起/查询中 是操作反馈，不是页面文案。"""
    for t in ("收起条件", "展开条件", "查询中...", "加载中", "请稍候"):
        assert ap._UI_FEEDBACK.match(t), t
    for t in ("查询成功0条", "请输入正确经度", "暂无数据"):
        assert not ap._UI_FEEDBACK.match(t), t


def test_filter_caps_actions():
    # 目标各不相同才测得到上限（同一目标会被去重压成 1）
    many = ["目标%d" % i for i in range(20)]
    plan = [{"phrase": PHRASES[0], "action": "click", "target": t} for t in many]
    assert len(ap.filter_plan(plan, many, HOVERS, PHRASES)) == ap.MAX_ACTIONS


@pytest.fixture()
def kb(tmp_path, monkeypatch):
    monkeypatch.setattr(sf, "_KB", str(tmp_path / "states"))
    sf.reset_cache()
    return tmp_path


class _Loc:
    """Playwright 的 .first 是属性；hover/click 都改写页面「当前文本」。"""

    def __init__(self, page):
        self.page = page
        self.first = self

    def hover(self, timeout=0):
        self.page.now = self.page.texts_after

    def click(self, timeout=0):
        self.page.now = self.page.texts_after


class _FakePage:
    """只实现补洞用到的最小面：evaluate 按 JS 内容分流，动作改写可见文本。"""

    def __init__(self, texts_after):
        self.now = ["页面标题", "查询"]
        self.texts_after = texts_after
        self.url = "http://x/vehicle-query"
        self.keyboard = self
        self.first = _Loc(self)

    def evaluate(self, js):
        if "TreeWalker" in js:                     # TEXT_JS：当前可见文本
            return list(self.now)
        if "role=menuitem" in js:                  # _CLICK_JS：可点元素名
            return list(CLICKS)
        if "aria-describedby" in js:               # _HOVER_JS：悬停候选
            return [{"text": "定位时间", "tip": ""}, {"text": "经纬度", "tip": ""}]
        return []

    def locator(self, sel):
        return self.first

    def get_by_text(self, t, exact=False):
        return self.first

    def get_by_role(self, role, name=None):
        return self.first

    def press(self, key):
        pass

    def screenshot(self, path=None, full_page=False):
        with open(path, "wb") as fh:
            fh.write(b"png")

    def wait_for_timeout(self, ms):
        pass


def test_probe_loop_into_facts(kb, monkeypatch):
    # 库里有断言账本的 text_unverified，事实库里没有 → 在待补清单
    from core.ui import assertion_cache
    cache = {"rows": {"预期A": {"evidence": "text_unverified#该车辆当前离线"}}}
    monkeypatch.setattr(assertion_cache, "load", lambda p: cache)
    assert ap.pending_phrases("P") == [PHRASES[0]]

    page = _FakePage(["该车辆当前离线", "定位时间不得早于经度"])
    monkeypatch.setattr(ap, "_call_llm", lambda prompt: [
        {"phrase": PHRASES[0], "action": "click", "target": "详情", "why": "弹窗"}])
    res = ap.probe_page_agent(page, "P", "/vehicle-query", [PHRASES[0]])
    assert res["ran"] == 1 and res["hits"] == [PHRASES[0]]
    # 闭环：补到的文案进了事实库，pending 必须清空（断言层据此升回真断言）
    assert sf.has(PHRASES[0], "P")
    assert ap.pending_phrases("P") == []


def test_repeat_click_same_popup_not_counted_twice(kb, monkeypatch):
    """真机回归：连点两次同一开弹窗按钮，第二次不能把同一批文案再算一遍新增。

    根因是基线取「此刻可见文本」——弹窗关掉后文案离开 DOM，下一步重开又算新增。
    正确语义是「累计已见」。
    """
    sf.reset_cache()
    page = _FakePage(["上级部门", "添加部门", "请选择部门类型"])
    monkeypatch.setattr(ap, "_call_llm", lambda p: [
        {"phrase": "", "action": "click", "target": "详情", "why": "弹窗"}])
    monkeypatch.setattr(ap, "candidates", lambda p: (["详情"], []))
    res = ap.probe_page_agent(page, "P", "/dept", ["上级部门"])
    assert res["ran"] == 1
    # 同一批文案只入库一次
    got = [c for c in sf.catalog("P") if c["probe"].startswith("agent:")]
    assert sum(len(c["added"]) for c in got) == 3
    # 再跑一次同一页：这些文案已在库/基线里，不应产生重复条目
    page.now = ["上级部门", "添加部门", "请选择部门类型"]
    ap.probe_page_agent(page, "P", "/dept", ["上级部门"])
    got2 = [c for c in sf.catalog("P") if c["probe"].startswith("agent:")]
    assert sum(len(c["added"]) for c in got2) == 3


def test_probe_no_candidates_no_llm(kb, monkeypatch):
    called = []
    monkeypatch.setattr(ap, "_call_llm", lambda p: called.append(p) or [])

    class Empty(_FakePage):
        def evaluate(self, js):
            return []
    res = ap.probe_page_agent(Empty(["x"]), "P", "/a", PHRASES)
    assert res["ran"] == 0 and not called          # 没候选就不该花 token
