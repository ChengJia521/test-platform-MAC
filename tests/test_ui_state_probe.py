"""只读状态探针：安全闸、试探生成、事实库读写、证据接线（2026-11-03）。

探针的价值是「把只在动作之后才出现的文案变成可断言的证据」，所以测试守三件事：
1. **安全闸不能松**：写操作按钮永远不能进白名单（宁可不采，也不能留副作用）；
2. **事实库不能脏**：噪声文案（纯数字/时间戳）不许入库，否则断言会假命中；
3. **证据接线不能虚**：没采到就是没有（不能因为「探过一轮」就放行一切文案）。
"""

import json

import pytest


# --------------------------------------------------------------- 安全闸
def test_safe_button_whitelist_and_blacklist():
    from core.ui.state_probe import safe_button
    for name in ("查询", "搜索", "筛选", "预览", "校验结果"):
        assert safe_button(name), name
    for name in ("删除", "保存", "提交", "导入数据", "上传", "导出", "发布", "退出",
                 "批量删除", "确认", "重置"):
        assert not safe_button(name), name
    assert not safe_button("")


def test_query_button_prefers_readonly():
    from core.ui.state_probe import query_button
    table = {"删除": {"role": "button"}, "查询": {"role": "button"},
             "某菜单": {"role": "menuitem"}}
    assert query_button(table) == "查询"
    assert query_button({"删除": {"role": "button"}}) == ""


def test_fields_of_prefers_default_context():
    from core.ui.state_probe import fields_of
    table = {"甲": {"role": "textbox"}, "乙@页签": {"role": "textbox"},
             "丙": {"role": "button"}, "丁": {"role": "combobox"}}
    assert fields_of(table) == ["甲", "丁"]
    assert fields_of({"乙@页签": {"role": "textbox"}}) == ["乙@页签"]


# --------------------------------------------------------------- 试探生成
def test_plans_shapes_and_valid_query_last():
    from core.ui.state_probe_plans import plans
    fields = ["请输入编号", "开始时间", "结束时间", "阈值分钟（选填, 5~10000）"]
    names = [p["name"] for p in plans(fields, {"请输入编号": "A1"})]
    assert names[0] == "empty_submit"
    assert names[-1] == "valid_query", "有效取值必须最后跑：它会把结果区填满"
    assert "time_reverse" in names
    assert "range_below_阈值分钟" in names and "range_above_阈值分钟" in names


def test_plans_without_values_skip_valid_query():
    from core.ui.state_probe_plans import plans
    names = [p["name"] for p in plans(["请输入编号"], {})]
    assert "valid_query" not in names, "没有真实取值就不该拿假值去撞后端"


def test_plan_desc_has_no_format_placeholder():
    """desc 是给人看的一整句，不能再留 %s 占位（历史上因此抛过 TypeError）。"""
    from core.ui.state_probe_plans import plans
    for p in plans(["请输入编号", "结束时间", "阈值（1~10）"], {"请输入编号": "A"}):
        assert "%s" not in p["desc"], p


def test_classify_by_form_words():
    from core.ui.state_probe_plans import classify, ranges_of
    kinds = classify(["开始日期", "阈值数量", "请输入编号"])
    assert kinds["time"] == ["开始日期"] and kinds["number"] == ["阈值数量"]
    assert kinds["text"] == ["请输入编号"]
    assert ranges_of("阈值（5~10000）") == (5.0, 10000.0)


def test_plans_isolate_each_field_except_the_first():
    """全空提交只会被第一个必填项拦住——其余字段必须各清一次才采得到提示。

    这是「提示文案只能写【待确认】」的直接病根：一轮全空只产出一条文案。
    """
    from core.ui.state_probe_plans import MAX_ISOLATE, plans
    fields = ["甲字段", "乙字段", "丙字段", "丁字段", "戊字段"]
    out = plans(fields, {})
    solo = [p for p in out if p.get("isolate")]
    assert [p["name"] for p in solo] == ["empty_one_乙字段", "empty_one_丙字段",
                                        "empty_one_丁字段"]
    assert len(solo) <= MAX_ISOLATE - 1, "字段再多也不能无限探，浏览器会崩"
    assert all(p["fills"] == [{"field": p["fills"][0]["field"], "value": ""}]
               for p in solo), "隔离轮只清这一个字段，其余交给页面默认值"


def test_isolate_plan_reloads_instead_of_clearing_all(kb):
    """隔离轮用重载取干净起点；清空全部字段会把页面默认值抹掉，等于白跑一轮。"""
    from core.ui import state_probe
    page = _FakePage()
    page.evaluate = lambda js, *a: (["甲字段", "乙字段", "丙字段"]
                                    if "input, textarea" in js else list(page.shown))
    calls = []
    ns = {"_fill": lambda pg, name, value: calls.append((name, value))}
    state_probe.probe_page(page, "甲项目", "/a", {}, url="http://x/a", ns=ns,
                           max_probes=9)
    assert page.reloads >= 1, "至少一条隔离试探发生了重载"
    assert ("甲字段", "") in calls, "非隔离试探仍走「清空全部字段」"


# --------------------------------------------------------------- 事实库
@pytest.fixture()
def kb(tmp_path, monkeypatch):
    from core.ui import state_facts
    monkeypatch.setattr(state_facts, "_KB", str(tmp_path / "states"))
    state_facts.reset_cache()
    yield state_facts
    state_facts.reset_cache()


def test_save_merges_tabs_and_has(kb):
    kb.save("甲项目", "/a", [{"name": "empty_submit", "action": "x", "shot": "",
                              "added": ["请输入编号"]}], url="http://x/a")
    assert kb.has("请输入编号", "甲项目")
    assert not kb.has("从没出现过的提示", "甲项目")
    kb.save("甲项目", "/a", [{"name": "empty_submit@页签", "action": "y", "shot": "",
                              "added": ["时间跨度不能超过7天"]}])
    assert kb.has("请输入编号", "甲项目") and kb.has("时间跨度不能超过7天", "甲项目")
    assert kb.summary("甲项目")["probes"] == 2, "不同页签的两轮要共存"


def test_save_drops_noise(kb):
    kb.save("甲项目", "/a", [{"name": "p", "action": "", "shot": "",
                              "added": ["123", "2026-11-03 09:00:00", "x", "有效提示"]}])
    assert kb.catalog("甲项目")[0]["added"] == ["有效提示"]


def test_has_is_substring(kb):
    kb.save("甲项目", "/a", [{"name": "p", "action": "", "shot": "",
                              "added": ["当前速度 60"]}])
    assert kb.has("速度", "甲项目")


# --------------------------------------------------------------- 证据接线
def test_page_evidence_falls_back_to_state_facts(kb, monkeypatch, tmp_path):
    from core.ui import page_evidence as ev
    monkeypatch.setattr(ev, "ROOT", str(tmp_path / "sel"))
    monkeypatch.setattr(ev, "_text_of", lambda p: "")
    kb.save("乙项目", "/a", [{"name": "p", "action": "", "shot": "",
                              "added": ["上传处理完成"]}])
    assert ev.has("上传处理完成", "乙项目") is True
    assert ev.has("根本没出现过", "乙项目") is False, "没采到就不能放行"


def test_page_evidence_no_project_still_passes(monkeypatch):
    """无项目上下文（离线/单测）放行：这条老行为不能因为接探针而破坏。"""
    from core.ui import page_evidence as ev
    assert ev.has("任意文案", "") is True


# --------------------------------------------------------------- 取值来源
def test_values_for_reads_project_config(tmp_path, monkeypatch):
    from core.ui import state_probe_values as v
    monkeypatch.setattr(v, "_ROOT", str(tmp_path / "projects"))
    cfg = tmp_path / "projects" / "丁项目" / "config"
    cfg.mkdir(parents=True)
    (cfg / "probe_values.json").write_text(
        json.dumps({"values": {"编号": "A1"}}, ensure_ascii=False), encoding="utf-8")
    got = v.values_for("丁项目", ["编号", "编号@页签", "无关字段"])
    assert got == {"编号": "A1", "编号@页签": "A1"}


# --------------------------------------------------------------- 探针主体
class _Loc:
    def __init__(self, n=1):
        self.n = n

    def count(self):
        return self.n

    def fill(self, value, timeout=0):
        return None


class _Keys:
    def __init__(self, page):
        self.page = page

    def press(self, key):
        self.page.shown.append("提交后的新提示")


class _FakePage:
    """最小假页：只提供探针用到的那几个方法（不启浏览器）。"""

    def __init__(self):
        self.shown = ["旧提示"]
        self.keyboard = _Keys(self)
        self.reloads = 0

    def reload(self, wait_until=None):
        self.reloads += 1
        self.shown = ["旧提示"]          # 重载后回到「动作前」的初始状态

    def evaluate(self, js, *a):
        return ["请输入编号"] if "input, textarea" in js else list(self.shown)

    def wait_for_timeout(self, ms):
        return None

    def screenshot(self, path=None, full_page=False):
        open(path, "wb").close()

    def get_by_role(self, role, name=None):
        return _Loc(0)

    def get_by_placeholder(self, name, exact=False):
        return _Loc(1)


def test_probe_page_collects_diff_and_skips_dirty(kb):
    from core.ui import state_probe
    page = _FakePage()
    ns = {"_fill": lambda pg, name, value: None}
    res = state_probe.probe_page(page, "甲项目", "/a", {}, url="http://x/a",
                                 ns=ns, max_probes=9)
    names = [p["name"] for p in res["probes"]]
    assert "empty_submit" in names
    added = [t for p in res["probes"] for t in p["added"]]
    assert "提交后的新提示" in added
    assert "旧提示" not in added, "动作前就有的字不能算新证据"


def test_probe_page_no_fields_returns_reason(kb):
    from core.ui import state_probe
    page = _FakePage()
    page.evaluate = lambda js, *a: []
    res = state_probe.probe_page(page, "甲项目", "/a", {}, ns={"_fill": lambda *a: None})
    assert res["probes"] == [] and res["skipped"]


def test_keep_rejects_widget_chrome(kb):
    """日期弹层的固定文案（月份/星期/确定/清空）不算证据：探针打开日历不是页面报错。"""
    from core.ui.state_facts import keep
    for text in ("清空", "确定", "12 月", "2026 年", "星期一", "09:30"):
        assert not keep(text), text
    for text in ("车牌号格式错误", "单次上传内容不超过 100 行"):
        assert keep(text), text


def test_shot_name_keeps_context(kb):
    """截图文件名要带页签后缀：不同页签的同名试探不能互相覆盖。"""
    one = kb.shot_of("甲项目", "/a", "empty_submit")
    two = kb.shot_of("甲项目", "/a", "empty_submit@页签A")
    assert one != two and "页签A" in two


# --------------------------------------------------------------- 面板作用域
class _Root:
    def __init__(self, fields=None, texts=None):
        self.fields = fields or []
        self.texts = texts or []

    def evaluate(self, js, *a):
        return self.fields

    def inner_text(self):
        return "\n".join(self.texts)


def test_panel_probe_uses_root_fields_and_tags_context(kb):
    """浮层下整页字段仍 visible：面板探针只能填面板内字段，证据带 @面板 后缀。"""
    from core.ui import state_probe
    page = _FakePage()
    page.evaluate = lambda js, *a: ["页面字段"]
    root = _Root(["面板字段"])
    res = state_probe.probe_page(page, "甲项目", "/a", {}, ns={"_fill": lambda *a: None},
                                 max_probes=1, context="甲面板", root=root)
    assert res["fields"] == ["面板字段"]
    assert res["probes"] and res["probes"][0]["name"].endswith("@甲面板")


def test_panel_probe_no_fields_skips_instead_of_falling_back(kb):
    from core.ui import state_probe
    page = _FakePage()
    res = state_probe.probe_page(
        page, "甲项目", "/a", {"页面字段": {"role": "textbox"}},
        ns={"_fill": lambda *a: None}, root=_Root([]))
    assert res["probes"] == []
    assert res["skipped"][0]["reason"] == "面板内没有可填字段"


def test_probe_failure_does_not_raise(kb, monkeypatch):
    from core.ui import recon_scan, state_probe

    def boom(*a, **k):
        raise RuntimeError("browser gone")

    monkeypatch.setattr(state_probe, "probe_page", boom)
    msg = recon_scan._probe_states(_FakePage(), "甲项目", "/a", {}, "")
    assert msg.startswith("状态探针失败")


# --------------------------------------------------------------- 复合控件清空
class _FakeWidgetPage:
    """只实现 icon_clear 用到的三个调用：evaluate / keyboard.press / wait。"""

    def __init__(self, hit: str, value):
        self.hit, self.value, self.pressed = hit, value, []
        self.keyboard = self

    def press(self, key):
        self.pressed.append(key)

    def wait_for_timeout(self, _ms):
        pass

    def evaluate(self, js, _name):
        return self.hit if "let box" in js else self.value


def test_icon_clear_requires_value_actually_empty():
    """点清空图标后必须回读值：点错了（实为下拉箭头）不能算「已清空」。

    风险是实的：`[class*=close]` 也会命中下拉箭头。如果这里返回 True，探针会在
    字段没清空的状态下提交，采到的提示属于上一个状态——存进事实库比没采到更糟。
    """
    from core.ui import state_probe_fill as f
    page = _FakeWidgetPage("el-icon-close", "蓝")
    assert f.icon_clear(page, "某字段") is False
    assert "Escape" in page.pressed, "点开的是浮层就要关掉，别留残留"

    assert f.icon_clear(_FakeWidgetPage("el-icon-close", ""), "某字段") is True
    assert f.icon_clear(_FakeWidgetPage("", ""), "某字段") is False, "没图标就认输"
