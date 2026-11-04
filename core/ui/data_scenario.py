"""上传数据的「场景」词表与场景断言骨架（从 data_files 拆出，单文件 ≤300 行）。

为什么要单独一个模块：场景识别是**纯词表 + 纯函数**，跟「扫描 data/ 目录、分配模块、
拼上传表达式」这些 IO 逻辑没有关系；混在一个文件里既超行数红线，也让「改一句断言文案」
必须翻过十几行路径处理代码。

对外的入口仍然是 `core.ui.data_files`（原样再导出 `scenario` / `scenario_asserts` /
`MAX_ROWS` / `_quote`），历史调用 `_df.scenario(...)` 不用改。
"""

from __future__ import annotations

import re

# 批量导入默认上限：数据行 > 该值即按「超限/截断」场景断言（文件名看不出场景时的兜底）。
# 先按 100 写死：一旦各模块上限不同（如实时位置 100、历史轨迹 500），
# 按产品配置改成 {模块: 上限} 或全局配置项，不要在这里加模块名分支。
MAX_ROWS = 100


def _quote(s: str) -> str:
    """把字符串写成 Python 字面量（注入到生成脚本里用）。"""
    return '"' + str(s).replace("\\", "\\\\").replace('"', '\\"') + '"'


# ------------------------------------------------------------ 场景识别
# 顺序即断言优先级：「结果均异常」也含「异常」，必须最先判；「超限」次之；
# 「未配置/空值」在「异常」之前，避免被泛化的「异常」抢走。
# 这里的关键词直接用于生成脚本里的 if/elif 条件（对 batch_file 做 in 判断）。
_SCEN_WORDS = (
    ("all_bad", ("结果均异常",)),
    ("overflow", ("超过", "超限", "超行")),
    # 留空：阈值是选填字段，「留空」用例（case73）取未配置阈值模板，流程应通过
    ("empty", ("空值", "必填缺失", "未配置", "未填充", "留空")),
    # 「未通过」：既有模板名（批量实时位置查询模板-全部行校验未通过）与用例措辞
    # （全部行字段校验未通过时【开始查询】置灰）共用同一个词，才能对上号
    # （2026-10-29 run 224405 test_45 因为模板名只有「未通过」没被识别 → 变 skip）。
    ("invalid", ("异常", "错误", "未通过")),
    ("normal", ("正向", "通过校验")),
)

# 识别场景用的正则要更严：句子里「查询时间跨度超过7天」不是行数超限，
# 只有「超过N条 / 超限 / 超行 / >N行」才算。顺序与 _SCEN_WORDS 一致。
_SCEN_PATTERNS = (
    ("all_bad", "结果均异常"),
    ("overflow", r"超过\s*\d+\s*(?:条|行)|超限|超行|>\s*\d+\s*行|>\s*\d+\s*条"),
    ("empty", "空值|必填缺失|未配置|未填充|留空"),
    ("invalid", "异常|错误|未通过"),
    ("normal", "正向|通过校验"),
)

# 否定式不算命中：「无超限提示」「非异常」说的是没有这个问题。
_NEG_PREFIX = "无不非禁止没"

SCEN_LABEL = {    "all_bad": "结果均异常：字段校验通过，但业务结果全部异常",
    "overflow": "超限：提示超过上限 / 仅解析前 N 行，不允许继续",
    "empty": "空值·未配置：必填缺失或阈值留空 → 逐行提示缺失项",
    "invalid": "异常·错误：校验失败 → 逐行提示错误（行号 + 原因）",
    "normal": "正向：上传成功 → 进入字段校验/查询环节，有结果反馈",
}

# ---------------------------------------------------- 词表外置（C3，2026-10-30）
# 叠加文件：config/vocab_scenario.json {"words": {场景:[词]}, "patterns":
#   {场景: 正则}, "labels": {场景: 文案}, "max_rows": int}.
# 叠加语义：words 追加、patterns/labels 按 场景 覆盖；新场景需三处一起给
# （words 认场景、patterns 出判定、labels 出断言文案）。use("") = 内置默认。
_SCEN_WORDS_DEFAULT = _SCEN_WORDS
_SCEN_PATTERNS_DEFAULT = _SCEN_PATTERNS
_SCEN_LABEL_DEFAULT = dict(SCEN_LABEL)
MAX_ROWS_DEFAULT = MAX_ROWS


def use(project: str = "") -> None:
    """重载场景词表：内置默认 ⊕ config/vocab_scenario.json。"""
    global _SCEN_WORDS, _SCEN_PATTERNS, SCEN_LABEL, MAX_ROWS
    try:
        from core import project_config as _pc
        from core import registry_schema as _rs
        ov = _pc.load(project, "vocab_scenario.json", None, cache=False) or {}
        errs = _rs.validate_vocab("scenario", ov)
        if errs:
            import warnings
            warnings.warn("vocab_scenario.json 有 %d 处不合规（首位：%s），"
                          "按空叠加处理" % (len(errs), errs[0]))
            ov = {}
    except Exception:                          # noqa: BLE001
        ov = {}
    words: list[tuple[str, tuple[str, ...]]] = [
        (s, tuple(w)) for s, w in _SCEN_WORDS_DEFAULT]
    order = [s for s, _ in words]
    for scen, extra in (ov.get("words") or {}).items():
        extra = [str(x) for x in (extra if isinstance(extra, list) else [extra])]
        if scen in order:
            i = order.index(scen)
            words[i] = (scen, tuple(list(words[i][1]) + extra))
        else:
            order.append(scen)
            words.append((scen, tuple(extra)))
    pats = dict(_SCEN_PATTERNS_DEFAULT)
    pats.update({str(k): str(v) for k, v in (ov.get("patterns") or {}).items()})
    labels = dict(_SCEN_LABEL_DEFAULT)
    labels.update({str(k): str(v) for k, v in (ov.get("labels") or {}).items()})
    _SCEN_WORDS = tuple(words)
    _SCEN_PATTERNS = tuple((s, pats[s]) for s, _ in words if s in pats)
    SCEN_LABEL = labels
    mr = ov.get("max_rows")
    MAX_ROWS = mr if isinstance(mr, int) and not isinstance(mr, bool) \
        and mr > 0 else MAX_ROWS_DEFAULT

# 断言骨架：拿不准的文案一律带 TODO，宁可让人改，也不留假断言。
_ASSERT = {
    # 全部结果异常时【查看结果】到底置灰还是消失，**没有页面证据**（未取过该场景的
    # 截图/DOM）。这里原来断 to_be_disabled 是猜的：真机 2026-10-29 子集 test_10
    # 直接报「element(s) not found」——按钮根本不在那一屏（反馈弹窗在【开始查询】后
    # 才出现）。按「断言必须有页面证据」的口径先下架，只留 TODO。
    "all_bad": ["pass  # TODO: 需人工确认（全部结果异常时【查看结果】置灰/消失/"
                "反馈文案）——无页面证据，暂不断言"],
    # 页面真实文案是「模板上传数据超 100 条，当前仅成功解析前 100 条…」（2026-10-28
    # 子集截图 test_15-2f80ae.png），不含连续的「超过」二字。
    # expect(page) 没有 to_contain_text（PageAssertions 无此方法，真机 3 条 broken：
    # test_15-空车牌 / test_19-未配置阈值·超100），断正文必须挂在 locator 上。
    "overflow": ['expect(page.locator("body")).to_contain_text("超 100 条")'],
    "empty": [  # 「未填充」文件的产品文案是「未检测到查询对象信息」，与「未通过」分流
               'expect(page.locator("body")).to_contain_text('
               '"未检测到" if "未填充" in batch_file else "未通过")'],
    "invalid": ['expect(page.locator("body")).to_contain_text("未通过")  # TODO: 确认未通过列表文案与行号列'],
    "normal": [  # 「数据校验」弹窗 +【开始查询】按钮：2026-10-28 真机截图证实
               'expect(page.get_by_text("数据校验")).to_be_visible()',
               'expect(page.get_by_role("button", name="开始查询")).to_be_visible()'],
}


def _hit(text: str, pattern: str) -> bool:
    for m in re.finditer(pattern, text):
        if m.start() and text[m.start() - 1] in _NEG_PREFIX:
            continue
        return True
    return False


def scenario(fname: str, rows: int = 0) -> str:
    """文件名场景词表 → 场景键；词表未命中但数据行超上限算 overflow，否则 unknown。

    否定式修复（2026-11-02，test_46/74 边界用例整批 skip 的根因）：标题/文件名里
    坏场景词**只以否定形式**出现（「无超限提示」「均通过校验」）时，用例断言的是
    「没有这类问题」→ 流程应正常走通 → normal。此前这些标题落 unknown，数据
    匹配器宁缺勿错直接返回空，光补数据文件也永远匹配不上。
    """
    text = str(fname)
    # 「异常列表/异常明细」是结果页要下载的报表名词，不是上传数据的场景
    # （test_51/77 是【正向】流程）。不剥掉会把正向用例误判成 invalid 场景，
    # 模块里没有 invalid 文件 → 整条被 skip（2026-10-28 实测）。
    text = text.replace("异常列表", "").replace("异常明细", "")
    negated_bad = False
    for name, pattern in _SCEN_PATTERNS:
        if name == "normal":
            continue                       # normal 词（正向/通过校验）最后判
        for m in re.finditer(pattern, text):
            if m.start() and text[m.start() - 1] in _NEG_PREFIX:
                negated_bad = True         # 否定式坏场景词：先记下，不当命中
                continue
            return name                    # 非否定命中：就是该场景
    if negated_bad:
        return "normal"                    # 只否定、不断言任何坏场景 → 正常流程
    for name, pattern in _SCEN_PATTERNS:
        if name == "normal" and _hit(text, pattern):
            return name
    if rows and rows > MAX_ROWS:
        return "overflow"
    return "unknown"


def scenario_asserts() -> list[str]:
    """parametrize 用例体尾部的场景断言：if/elif 链按 batch_file 自动分流。"""
    out = ["    # —— 场景断言：按数据文件名自动识别（词表见 core/ui/data_scenario.py）——"]
    for i, (name, words) in enumerate(_SCEN_WORDS):
        kw = "if" if i == 0 else "elif"
        cond = " or ".join(f'{_quote(w)} in batch_file' for w in words)
        out.append(f"    {kw} {cond}:")
        out.append(f"        # {SCEN_LABEL[name]}")
        out.extend("        " + ln for ln in _ASSERT[name])
    out.append("    else:")
    out.append("        # TODO 按产品预期补断言：文件名不在场景词表内"
               "（结果均异常/超限/空值/未配置/异常/正向）")
    out.append("        pass")
    return out
