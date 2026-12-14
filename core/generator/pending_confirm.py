"""缺输入信息标记 + 待产品确认清单自动汇总（2026-10-30）。

PRD 未定义提示文案 / 边界值 / 输入类型时，给用例备注打上
「待产品确认（T-xx）」标记并汇总成清单——人工只看这一份做决策。
原则：照常生成保证不漏测，但引用未确认文案的预期不得做硬断言
（脚本翻译层看到该标记会留 TODO，不判 PASS/FAIL）。

三类检测（宁可漏报不误报）：
- 文案：预期里「」引号文案在 PRD 全文找不到，且像用户可见提示；
- 边界值：【边界】用例步骤/预期里的数值在 PRD 全文一个都找不到；
- 输入类型：用例引用的控件类型词（下拉/单选/上传…）PRD 全文从未出现。
"""

from __future__ import annotations

import io
import os
import re

from core.pending_mark import MARK

_QUOTE = re.compile(r"[「\"“]([^」\"”]{2,30})[」\"”]")
_DIGIT = re.compile(r"\d+(?:\.\d+)?")

# 用户可见文案特征（与验收轮 true_fabrications 同口径）。
_COPY_HINT = ("暂无", "不能", "无法", "异常", "失败", "错误", "提示", "最多",
              "至少", "请", "禁止", "未", "超出", "不支持", "超过", "上限",
              "锁定", "重试", "校验", "格式", "不足", "不可", "已")

# 通用兜底词：PRD 没写原文也算合理表达，不算臆造。
_GENERIC_OK = ("成功", "失败", "查询", "提示", "确认", "请", "重新",
               "不能为空", "拦截", "置灰")

# 控件类型词：用例引用了它而 PRD 从未定义 → 输入类型待确认。
# 「输入框」**不在**表里：它是文本输入的默认形态，几乎所有步骤都这么写
# （「在「X」输入框输入…」），PRD 不写它是常态，不是缺口。真机 2026-11-04：
# 它让「分页总数显示为 0」那条空态用例报出「控件形态待确认」——纯噪声。
_TYPE_WORDS = ("下拉", "单选", "多选", "勾选", "上传", "富文本",
               "日期选择", "时间选择", "开关", "滑块", "级联")

_KIND_DESC = {
    "文案": "提示/空态文案未在 PRD 定义，确认前不得做硬断言",
    "边界值": "边界数值未在 PRD 定义（由规则推导），需产品确认取值口径",
    "输入类型": "用例引用的控件类型 PRD 未定义，需产品确认交互形态",
    "图片规格": "字段规格只存在于图片/截图里，平台不解析图片，需产品补文字版",
}

# ---------------------------------------------------------------- 图片内嵌规格
# 口径（2026-10-31 定）：PRD 把字段规格画在图片里、或只给纯下拉截图时，平台**不解析
# 图片、不引入 OCR**——这类规格一律进待澄清清单，由产品补文字版，绝不猜选项与边界。
IMAGE_KIND = "图片规格"
IMAGE_WORDING = ("PRD 以图片内嵌字段规格表 / 纯下拉截图给出字段规格，平台不解析图片内容"
                 "（不引入 OCR 依赖）：该字段规格一律进待澄清，需产品补充文字版")
_IMG_MARK = re.compile(r"(【图\s*\d+[^】]*】|（图\s*\d+[^）]*）|\(图\s*\d+[^)]*\)"
                       r"|见截图|如下图|截图见|图片|图示|截屏)")
_SPEC_HINT = ("规格", "字段", "下拉", "选项", "枚举", "校验", "长度", "必填",
              "取值范围", "格式", "字段名", "默认值")


def scan_images(prd_text: str) -> list[dict]:
    """找出「规格只存在于图片里」的段落，产出固定的待澄清条目（同一 PRD 只报一条）。

    判定：同一行里既有图片标记、又有规格类词（字段/下拉/选项/校验…）。
    宁可漏报不误报——只在明确把规格画进图片时才报。
    """
    for line in str(prd_text or "").splitlines():
        if not _IMG_MARK.search(line):
            continue
        if any(k in line for k in _SPEC_HINT):
            return [{"id": "", "kind": IMAGE_KIND, "title": "图片内嵌字段规格",
                     "expect": IMAGE_WORDING}]
    return []


def _norm(text: str) -> str:
    """归一化后做「是否出现在 PRD」判断：去空白 + 全角数字转半角。"""
    s = str(text or "")
    table = str.maketrans("０１２３４５６７８９．", "0123456789.")
    return re.sub(r"\s+", "", s.translate(table))


_UNIT_TOKEN = re.compile(r"(\d+)\s*(?:个)?\s*(月|天|位|条|行|张|元|个|小时|分钟)")


def _prd_defines_number(case_text: str, prd_text: str) -> bool:
    """PRD 是否定义了该用例字段的数值规则（越界测试不算缺边界值）。

    主判据仍是「语义最匹配行含数字」（2026-10-30 口径）。长 PRD 下最匹配行
    常被不含数字的描述句抢走，端点其实写在别的行 → 判成「PRD 未定义」，
    把从 PRD 抄来的端点、以及按 trio 规则 ±1 自造的越界值一起问给产品
    （2026-11-13 实测 13 条：6个月/30天/5位/20个 PRD 里全有）。
    兜底只认**数字 + 通用量词**这个语言形态，不含任何业务词：
    端点在 PRD 出现，或相邻数值（±1，即 trio 的另一端）出现，都算已定义。
    这是纯增量，主判据命中时行为不变。
    """
    from core.generator.traceability import _score
    text = str(prd_text or "")
    best_line, best = "", 0.0
    for line in text.splitlines():
        s = _score(case_text, line)
        if s > best:
            best, best_line = s, line
    if _DIGIT.search(re.sub(r"^\s*\d+[、.]", "", best_line)):
        return True
    for num, unit in _UNIT_TOKEN.findall(str(case_text or "")):
        n = int(num)
        for near in (n, n - 1, n + 1):
            if near >= 0 and re.search(
                    str(near) + r"\s*(?:个)?\s*" + re.escape(unit), text):
                return True
    return False


def _kind_of(case: dict, prd_norm: str, prd_raw: str,
             known: set[str] | None = None) -> tuple[str, int, str]:
    """返回 (待确认类型, 预期里的插入位置, 缺失的那个片段)。

    第三个返回值是**真正缺的那段文案**（引号里的原文），不是整段预期结果。
    2026-11-03 修：原先清单里出现过整段预期结果当「待确认问题」——
    那是把用例正文抄进提问栏，产品根本没法回答（实测 T-11~T-15 五条）。

    位置只对「文案」类给得出（引号匹配结束时就是插入点）；边界值与输入类型
    是整条用例级判断，没有对应句子，交给调用方追加到末尾。
    一次只报最主要的一类：【边界】先看边界值（更根本的缺口），再看文案/输入类型。
    """
    known = known or set()
    title = str(case.get("用例标题", "") or "")
    expect = str(case.get("预期结果", "") or "")
    steps = str(case.get("测试步骤", "") or "")

    if title.startswith("【边界】"):
        # 只看**步骤**里的数字：那是「填进去的取值」。预期里的数字是展示值——
        # 「分页控件显示总数为 0」曾被当成字段边界缺失报出去（2026-11-04 实证
        # 的 T-09），产品看到只会觉得平台没读懂自己的用例。
        body = re.sub(r"(?m)^\s*\d+、", "", steps)
        digits = _DIGIT.findall(body)
        # PRD 已定义该字段的数值规则（最匹配行含数字）→ 越界取值属合法
        # 推导，不算缺口；最匹配行无数字（PRD 压根没给数值）才报。
        if digits and not _prd_defines_number(title + steps, prd_raw):
            return "边界值", -1, ""

    for m in _QUOTE.finditer(expect):
        frag = m.group(1).strip()
        if len(frag) < 3 or _norm(frag) in prd_norm or _norm(frag) in known:
            continue
        if any(k in frag for k in _GENERIC_OK) and len(frag) <= 4:
            continue
        if any(k in frag for k in _COPY_HINT):
            return "文案", m.end(), frag

    for w in _TYPE_WORDS:
        # 归一化后再比：PRD 写成「金额（元）」、用例写「金额」，逐字节比会把
        # PRD 已经写明的输入类型当成缺口问出去（2026-12-14 缺陷⑤）。
        if w in title + steps and _norm(w) not in prd_norm:
            return "输入类型", -1, w
    return "", -1, ""


def _missing_hint(kind: str, case: dict) -> str:
    """没有具体片段时（边界值/输入类型），给一句**能直接问产品**的话。

    不能退化成整段预期结果——那是把用例正文抄进提问栏（2026-11-03 实测：
    T-11~T-15 五条「问题」全是预期正文，产品无从回答）。这里按类型说清
    「缺的是哪一项」，配合用例标题就能定位。
    """
    title = str(case.get("用例标题", "") or "")
    if kind == "边界值":
        return f"{title}：该字段的取值边界 PRD 未定义，需产品给出上下限与越界提示文案"
    if kind == "输入类型":
        return f"{title}：该字段的控件形态与校验规则 PRD 未定义，需产品补充"
    return f"{title}：该用例引用的口径 PRD 未定义，需产品确认"


def scan(cases: list[dict], prd_text: str,
         annotate: bool = True, known: list[str] | None = None) -> dict:
    """逐条用例检测缺输入信息；annotate=True 时直接改写备注（T-xx 序号）。

    known：页面实测文案（`page_texts.known_texts`）。引号里的话只要在库里，
    就不是「缺文案」——证据已到手，再问一遍是给产品添堵。
    """
    prd_norm = _norm(prd_text)
    known_norm = {_norm(t) for t in (known or []) if str(t or "").strip()}
    items: list[dict] = []
    by_kind: dict[str, int] = {}
    for case in cases:
        kind, pos, frag = _kind_of(case, prd_norm, str(prd_text or ""), known_norm)
        if not kind:
            continue
        tid = "T-%02d" % (len(items) + 1)
        item = {
            "id": tid,
            "kind": kind,
            "title": str(case.get("用例标题", ""))[:50],
            # 「引用内容」= 真正缺的那段（引号原文），不是整段预期结果。
            # 整段预期塞进提问栏等于让产品读用例正文（2026-11-03 实测事故）。
            "expect": frag or _missing_hint(kind, case),
        }
        items.append(item)
        by_kind[kind] = by_kind.get(kind, 0) + 1
        if annotate:
            note = str(case.get("备注", "") or "")
            # 位置写进备注（2026-11-01）：以前是往**预期正文**里插 `【待确认】`，
            # 正文带着这个标记去评审，看起来像没做完。现在正文保持干净，位置信息
            # 记在备注，断言层读备注判死（`pending_mark.pending_lines`）。
            # 只搬「平台自己追加的裸标记」：模型内联的 `【待确认具体条数】` 带信息，
            # 留在正文更有用，且净化后能救回可判定部分（A1 的收益不受影响）。
            expect = str(case.get("预期结果", "") or "")
            where = ""
            if 0 <= pos <= len(expect):
                from core.ui.assertion_map import split_expect
                line_no = len(split_expect(expect[:pos]))
                if line_no:
                    where = "·预期第%d句" % line_no
            tag = f"待产品确认（{tid}）{_KIND_DESC[kind]}{where}"
            case["备注"] = (note + "｜" + tag) if note else tag
    # 图片内嵌规格放最后：它是整批共同的缺口、不绑单条用例，编号接在用例条目之后。
    for it in scan_images(prd_text):
        it["id"] = "T-%02d" % (len(items) + 1)
        items.append(it)
        by_kind[it["kind"]] = by_kind.get(it["kind"], 0) + 1
    return {"items": items, "count": len(items), "by_kind": by_kind}


def write_report(res: dict, path: str, source: str = "") -> str:
    """把 scan 结果写成待产品确认清单 Markdown，返回文件路径。"""
    items = res.get("items") or []
    lines = ["# 本次待产品确认清单", ""]
    if source:
        lines.append(f"- 来源：{source}")
    lines += [f"- 生成时间口径：本次生成自动汇总（共 {len(items)} 条，"
              "人工只看本清单做决策）",
              "- 用法：确认后回填断言缓存；确认前引用下列信息的预期不得硬断言", ""]
    if not items:
        lines.append("本次生成无需产品确认的缺输入信息。")
    else:
        lines += ["| 编号 | 类型 | 用例 | 引用内容 | 说明 |", "|---|---|---|---|---|"]
        for it in items:
            lines.append(f"| {it['id']} | {it['kind']} | {it['title']} "
                         f"| {it['expect']} | {_KIND_DESC.get(it['kind'], '')} |")
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with io.open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return path
