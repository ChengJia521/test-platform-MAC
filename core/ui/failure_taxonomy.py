"""失败定性（F/C/E/B）+ 根因聚类：把 allure 失败信息翻译成「该改什么」。

为什么要单列一层：`web_agent.spec.classify` 只分「脚本 / 产品 / 环境」三档，
够判责、不够排工。真机 91 条失败里，真正要动定位器的（F/C）和要动断言真值的
（E/B）修法完全不同，混在一起就只能一条条看。

四类（用户口径）：
    F  定位未命中：元素名字/role 根本没命中（「找不到字段」「找不到可点击的」）
    C  等待/交互超时：元素/页面没到可交互状态（wait_for / to_be_visible 超时）
    E  断言真值不符：有值但和期望不一致（期望抄了用例预期而非实际输入/页面值）
    B  断言对象不符：期望的文案在页面上根本不存在（断言选错对象或页面没到）
    S  未实现（生成期就跳过），不算失败

根因（root）是给修复用的：同一 root 的失败一次修完，不要逐条试。
"""

from __future__ import annotations

import re

F, C, E, B, S = "F", "C", "E", "B", "S"

# 元素名「抽取坏了」的典型形态：拿走动词尾巴（后不关闭页面）、带残留括号（数据】）、
# 或者干脆是半个句子。这类不是页面没有，是翻译器切错了名字。
_BAD_NAME = re.compile(r"^[后并再且]|】|】$|^的|页面$|^点击|，|。")

# 时间/默认值类断言失败的语言信号：期望值本身是「近N天/N小时」这类相对默认值，
# 或字段名/文案带 时间/时段/日期——这类断言只能弱验证（见 assertion_time）。
_TIME_HINT_RE = re.compile(r"近\s*\d+\s*[Hh天日]|时间|时段|日期")

# 项目专属触发词（外置 config/vocab_failure.json，通用性红线：业务词不进代码）：
# - select_fields：映射表里记为自定义下拉（select-container）的字段名；
# - panel_words：上传类功能的入口/面板名（如「××批量入口」）。
_SELECT_FIELDS: tuple = ()
_PANEL_WORDS: tuple = ()


def use(project: str = "") -> None:
    """加载项目失败归因词表；use("")（或无配置）= 清空为纯通用判定。"""
    global _SELECT_FIELDS, _PANEL_WORDS

    def _words(vals) -> tuple:
        if isinstance(vals, str):
            vals = [vals]
        out = []
        for v in (vals or []):
            v = str(v or "").strip()
            if v:
                out.append(v)
        return tuple(out)

    try:
        from core import project_config as _pc
        from core import registry_schema as _rs
        ov = _pc.load(project, "vocab_failure.json", None, cache=False) or {}
        errs = _rs.validate_vocab("failure", ov)
        if errs:
            import warnings
            warnings.warn("vocab_failure.json 有 %d 处不合规（首位：%s），"
                          "按空叠加处理" % (len(errs), errs[0]))
            ov = {}
    except Exception:                          # noqa: BLE001
        ov = {}
    _SELECT_FIELDS = _words(ov.get("select_fields"))
    _PANEL_WORDS = _words(ov.get("panel_words"))


use("")                                     # 导入期还原纯通用判定

_ROOTS = (
    # (root, 匹配条件(head, element, cls), 一句话修法)
    ("select-container-role",
     lambda h, n, c: bool(n) and n in _SELECT_FIELDS,
     "该字段在映射表里是自定义下拉（select-container），但脚本角色白名单不含它 → 补角色"),
    ("upload-panel-not-open",
     lambda h, n, c: "input[type=file]" in h or any(w in h for w in _PANEL_WORDS),
     "上传入口未打开 → 上传前先打开对应入口/页签，再 set_input_files"),
    ("name-extraction",
     lambda h, n, c: _is_bad_name(n),
     "元素名被切坏（动词/括号残片）→ 修 step/action 的名字抽取"),
    ("table-locator",
     lambda h, n, c: 'locator("table")' in h or n in ("table", "表格"),
     'locator("table").first 命中隐藏的日历表 → 改可见表格定位'),
    ("assert-time-default",
     lambda h, n, c: c == E and bool(_TIME_HINT_RE.search(h)),
     "时间/默认值类断言（相对时段、默认值）→ 降为弱断言（页面可达、无报错）"),
    ("assert-truth-mismatch",
     lambda h, n, c: c == E,
     "断言真值抄了用例预期 → 对齐实际输入值/实际页面值（含 maxlength 截断）"),
    ("map-canvas",
     lambda h, n, c: ("地图" in h or "轨迹" in h or "图标" in h
                      or "时间轴" in h or "canvas" in h.lower()),
     "地图 canvas 无 DOM 元素可点 → 坐标点击/像素标记"),
    ("ctx-miss",
     lambda h, n, c: "缺切换" in h,
     "字段在另一个 tab → 自动补「切换到该 tab」再操作"),
    ("page-not-reached",
     lambda h, n, c: any(w in h for w in ("结果反馈", "详情页", "下载中心",
                                         "结果列表", "字段校验")),
     "用例缺前置流程（上传/开始查询），页面根本没到 → 补前置或转人工"),
    ("precondition-gap",
     lambda h, n, c: any(w in h for w in ("开关", "明细", "播放", "导出",
                                          "勾选", "返回", "取消", "上传")),
     "动作依赖前一步的页面状态（列表/详情/回放）→ 补前置导航或转人工"),
)

_TRUE_VALUE = re.compile(r"Locator expected to have Value '([^']*)'")
_ACTUAL = re.compile(r"Actual value: ([^\n]*)")
_EXPECT_TEXT = re.compile(r"Locator expected (?:not )?to contain text '([^']*)'")
_MISS_FIELD = re.compile(r"找不到字段「([^」]*)」")
_MISS_CLICK = re.compile(r"找不到可点击的「([^」]*)」")


def _is_bad_name(name: str) -> bool:
    return bool(name) and bool(_BAD_NAME.search(str(name)))


def _node_name(msg: str) -> str:
    """从「waiting for get_by_role("button", name="X")」里取被找的元素名。"""
    m = re.search(r'get_by_role\([^)]*name="([^"]*)"', msg)
    if m:
        return m.group(1)
    m = re.search(r'get_by_(?:text|placeholder|label)\("([^"]*)"', msg)
    return m.group(1) if m else ""


def classify(message: str) -> dict:
    """一条失败信息 → {cls, root, element, expect, actual, why}。"""
    msg = str(message or "")
    if msg.startswith("Skipped") or "未实现" in msg[:80]:
        return {"cls": S, "root": "unimplemented", "element": "",
                "expect": "", "actual": "", "why": msg[:120]}

    mf, mc = _MISS_FIELD.search(msg), _MISS_CLICK.search(msg)
    tv, av = _TRUE_VALUE.search(msg), _ACTUAL.search(msg)
    et = _EXPECT_TEXT.search(msg)
    element = (mf or mc).group(1) if (mf or mc) else _node_name(msg)
    expect = tv.group(1) if tv else (et.group(1) if et else "")
    actual = (av.group(1).strip() if av else "")

    if mf or mc:
        cls = F
        why = "元素未命中（%s）" % ("字段" if mf else "可点击")
    elif "等待目标可交互失败" in msg or "Locator.wait_for" in msg \
            or "bounding_box:" in msg or "Timeout 15000ms" in msg:
        cls = C
        why = "等待可交互超时（元素不在 DOM 或一直不可见）"
    elif tv and actual:
        # 有实际值却不等：E。截断（maxlength）与「期望抄错」都归这里，
        # 因为两者的修法一样——真值对齐实际输入，不能拿用例预期里的值当准。
        cls = E
        why = ("期望值 %r 与实际 %r 不一致（页面截断或期望抄了用例预期）"
               % (expect, actual))
    else:
        cls = B
        why = ("期望文案 %r 页面上不存在（断言对象/场景不符）" % expect) if expect \
            else "断言对象不存在（元素未找到）"

    # 根因只看「首行 + waiting for 那一行」：后面的 Actual value / Aria snapshot
    # 是整页正文，必然出现页面上的字段文案，拿全文判断会把一半失败误聚到
    # 同一根因（实测：33 条被判成 select-container）。
    _lines = msg.splitlines()
    _wait = next((ln for ln in _lines if "waiting for" in ln), "")
    head = (_lines[0] if _lines else "") + " " + _wait
    root, fix = "unclassified", ""
    for name, cond, how in _ROOTS:
        try:
            if cond(head, element, cls):
                root, fix = name, how
                break
        except Exception:                     # noqa: BLE001  条件里只做字符串判断
            continue
    return {"cls": cls, "root": root, "element": element, "expect": expect,
            "actual": actual, "why": why, "fix": fix}


def summarize(items: list[dict]) -> dict:
    """按类与根因聚合：{by_cls, by_root, total}。"""
    by_cls: dict[str, int] = {}
    by_root: dict[str, dict] = {}
    for it in items:
        d = it.get("diag") or {}
        cls, root = d.get("cls", "?"), d.get("root", "?")
        by_cls[cls] = by_cls.get(cls, 0) + 1
        cell = by_root.setdefault(root, {"count": 0, "cls": cls,
                                         "fix": d.get("fix", ""), "cases": []})
        cell["count"] += 1
        if len(cell["cases"]) < 8:
            cell["cases"].append(it.get("case", ""))
    return {"total": len(items), "by_cls": by_cls, "by_root": by_root}
