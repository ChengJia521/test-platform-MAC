"""预期结果守卫：拦住「写了但翻不成断言」的句子，在生成期就要求改。

为什么需要（2026-11-03 真机 run 20261103-140559 全量盘点）：369 句预期里 132 句
落 TODO，最大一类是「预期无可确定性抽取的字面量」60 句。逐句看下来，其中**27%
不是缺证据、也不是技术做不到，而是预期写错了对象**：

    模板填写完成，共10行数据            ×11   这是测试数据准备，不是页面结果
    提交导出任务                        ×5    这是动作复述，页面没有可断点

这两类断言层救不了（任何翻译策略都变不出一个页面观察点），只能在**写作时**纠正。
把结论丢给断言层，结果就是 TODO 数量虚高、可判定率被拉低，评审看到的是「没做完」
而不是「这句本就不该这么写」。

判据只有一条红线：**句式**。不认业务词、不认模块名，换项目照样成立。
宁少报不误报——只收「整句就是数据准备 / 整句就是动作复述」两种高置信形态；
句子里但凡带了页面观察点（显示/提示/出现…），一律放行交给断言层处理。

本模块只出**提示**，不阻断交付：预期表述有误是要人改的，卡住生成等于零产出
（与八维缺维、G10 设计方法同一分级口径）。
"""

from __future__ import annotations

import re

# 页面观察点：句子里出现这些词，说明作者确实在描述「页面变成什么样」，
# 哪怕同时混了数据准备的话，也交给断言层去抽，不进本守卫。
_OBSERVE = re.compile(
    r"显示|展示|呈现|提示|报错|出现|可见|变为|变灰|置灰|禁用|不可点|可点击|高亮"
    r"|跳转|进入|打开|关闭|弹出|刷新|消失|选中|勾选|排序|为空|无数据|暂无|已生成文件")

# 页面构件词：主语是页面的句子，不是「数据准备好了」。
_PAGE_NOUN = re.compile(
    r"页面|界面|列表|表格|弹窗|浮窗|对话框|控件|按钮|输入框|下拉框|页签|面板|区域|详情")

# ① 数据准备：整句就是「某物准备好/填写完/构造完成」的陈述。
# 动词收通用的准备动作，宾语不限——把「模板/文件/数据/脚本」写进正则就等于
# 把业务词焊进代码（通用性红线），这里只靠「完成/完毕/就绪」这个完结态判定。
_PREP_DONE = re.compile(
    r"(?:填写|填好|准备|构造|生成|制作|整理|录入|创建|搭建)\s*(?:完成|完毕|就绪|好)")
# 数字陈述：「共10行数据」「共 3 条」——数据侧的量化，不是页面观察。
_COUNT = re.compile(r"共\s*\d+\s*[行条个辆台份]|\d+\s*[行条个辆台份]\s*(?:数据|记录|文件)?")

# ② 动作复述：整句只有一个「做了什么」，没有任何结果描述。
# 「提交」要单独列为谓语：真机实测 5 句「提交导出任务」全落在无字面量兜底——
# 断言层旧表里「提交」只当过宾语（执行提交），没当过谓语。
_REPLAY_VERB = re.compile(r"^(?:执行|完成|进行|点击|触发|提交|保存|发起|开启)")

# 动作复述的宾语限定：剩下的部分必须是「动作/流程」类词，否则
# 「提交成功」这种是状态陈述（该走状态文案断言），不能当复述。
_PROCESS_TAIL = re.compile(
    r"^(?:导入|导出|删除|保存|提交|查询|搜索|新增|编辑|修改|上传|下载|校验|任务|操作|请求)")

# ③ 双分支条件句：一句预期里出现**两个以上**条件标记（若/如果/一旦…），
#    说明作者把「条件成立时 A、不成立时 B」写进了同一条预期。断言层只能断一边，
#    另一边必然落空——这类句子的正确处置是**拆成两条用例**（条件两态各一条），
#    而不是让它带着两个互斥真值进脚本。单个「若…则…」是正常写法，不拦。
_COND = re.compile(r"若|如果|假如|倘若|一旦")

# ⑤ 把判定推给实测（E9）：预期写「以实测为准」，等于这条用例没有预期。
# 只收「去掉这个短语后什么都不剩」的句子：阈值矩阵生成的「本条应报缺陷；提示文案
# 以实测为准」前半句是可判的，硬拦会把正常批次拖进无穷返修（口径同 E4-E6/G10）。
_PUNT = re.compile(
    r"[（(，,]?\s*以(?:页面)?(?:实测|实际(?:测试|运行)?)(?:结果|现象)?为准\s*[）)，,]?")
# 判定锚点：去掉推脱短语后还剩这些词，说明作者给了可判结论，不算空预期。
# 不收「失败/成功」：它们常以名词出现（「失败原因」），撑不起一个可判结论。
_PUNT_ANCHOR = re.compile(
    r"拦截|拒绝|阻止|不允许|禁止|报缺陷|为空|无数据")

# ⑥ 值位空缺（E10）：句子停在「显示/更新为/跳转至」上，后面没有值。
#    判例来源（2026-12-10，20 条人工裁决）：10 条不可交付里 6 条是这种——
#    生成器把截断的半句当预期写了进去，断言层只能落 TODO，评审却读不出缺什么。
#    只收这几个收尾动词；不收「提示」——「页面无报错提示。」是完整否定句，收它会误伤。
_EMPTY_TAIL = re.compile(
    r"(?:显示为|显示|更新为|更新成|跳转至|跳转为|变更为)[\s，,。；;、]*$")
# 前面是否是否定词：「该条不显示」「未跳转至」都是可判结论，不是缺值。
_NEG_BEFORE = re.compile(r"[不未无勿别禁]|取消")
# 分句边界：值位空缺按分句判，一行预期里任一分句缺值就算缺（见 judge()）。
_CLAUSE = re.compile(r"[、，,；;]")
# 状态谓语收尾：「不再显示」「仍显示」「遮蔽显示」都是完整结论（2026-12-10 判例
# UI-044 一类判 Y 的句子），只有「显示 + 标点/句尾」才是缺值。
_STATE_TAIL = re.compile(r"(?:不再|仍|已|未|不|继续|遮蔽|始终|均|都)显示[\s，,。；;、]*$")
# 空宾语提示（2026-12-10 判例 UI-007 判 N）：「页面提示」后面什么都不跟——执行人
# 不知道看什么。回指主语的「页面提示提示…」、带字面值的、否定式都放行（UI-044 判 Y）。
_EMPTY_PROMPT = re.compile(r"(?:^|[，,；;。\s]|页面)(?![^，,；;。\s]{0,6}(?:「|无|错|异|未|类))"
                           r"[^，,；;。\s]{0,5}?提示[\s，,。；;]*$")

# ⑦ 占位页面名（E11）：「跳转至（页面名待确认）」把未定的页面名带进了交付。
#    这不是【待确认】标记（那种该保留），而是草稿占位符留在了正文。
_PAGE_PLACEHOLDER = re.compile(
    r"[（(][^）)]{0,8}待确认[^）)]{0,8}[)）]|页面名称?待确认")

CODES = {
    "E4": "预期写的是测试数据准备（不是页面可观察结果）",
    "E5": "预期是动作复述（只描述做了什么，页面无可断点）",
    "E6": "一句预期里写了两个互斥条件分支（无法单条断言）",
    "E7": "预期整句没有可观测落点（「正常展示」这类，改坏了也判不出来）",
    "E9": "预期把判定推给实测（「以实测为准」，交付稿里没人会去实测）",
    "E10": "预期停在「显示/更新为/跳转至」上，后面没有值",
    "E11": "预期里留着「页面名待确认」这类占位符（页面名还没定）",
}

# 改写建议：只给方向，不给具体业务话术——具体文案要回需求/页面取。
HINTS = {
    "E4": "把数据准备移到「前置条件」；预期改写为页面上的观察点，"
          "如「结果列表显示 N 行」并给出可断的具体值",
    "E5": "补上该动作的页面反馈，如「提交后任务列表新增一条状态为处理中的记录」"
          "（写明具体状态文案或数值）",
    "E6": "拆成两条用例：条件成立一条、条件不成立一条，每条只写一个分支的预期",
    "E7": "指出看哪个区域、什么值或什么状态，如「结果区显示 N 行、"
          "首行为所查 <对象>，无错误提示」；具体数值缺证据就标「【待确认】」",
    "E9": "把「以实测为准」换成可判结论：「提交被拦截，页面出现该字段的错误提示」"
          "「结果区显示 0 行、提示无匹配数据」；文案缺证据标「【待确认】」",
    "E10": "把收尾动词后面的值补上：显示「审核不通过」、更新为「待审核」、"
           "跳转至「<页面名>」；取值缺证据标「【待确认】」",
    "E11": "把占位符换成确定的页面名；定不下来就标「【待确认】」由产品确认，"
           "不要留草稿占位符",
}


def judge(text: str) -> tuple[str, str]:
    """一条预期句 → (缺陷码, 说明)。空串表示「没意见，交给断言层」。

    返回两个空串是常态：本模块是守卫不是分类器，绝大多数预期不该被它拦。
    """
    src = str(text or "").strip()
    if not src:
        return "", ""
    # 把判定推给实测先判：这类句子里往往带「提示/报错」等观察词，会被放行漏掉。
    if _PUNT.search(src):
        rest = _PUNT.sub("", src).strip(" （）()，,。；;")
        if not (_OBSERVE.search(rest) or _PUNT_ANCHOR.search(rest)):
            return "E9", src
    # 值位空缺 / 占位页面名：必须放在「含观察词就放行」之前——「审核状态显示」
    # 恰好含「显示」，会被当成正常观察句放过去。
    if _EMPTY_PROMPT.search(src):
        return "E7", src
    if _STATE_TAIL.search(src):
        return "", ""
    # 按分句判：一行里「…展示表单，审核状态显示」只有最后一节缺值，整句末尾
    # 有值时旧判法就漏了（2026-12-10 判例 UI-010/024/035 都是这种形态）。
    for clause in (src, *_CLAUSE.split(src)):
        clause = clause.strip().strip("。")
        if not clause or _STATE_TAIL.search(clause):
            continue
        m = _EMPTY_TAIL.search(clause)
        if m and not _NEG_BEFORE.match(clause[max(0, m.start() - 1):m.start()]):
            return "E10", clause
    if _PAGE_PLACEHOLDER.search(src):
        return "E11", src
    # 双分支条件句先判：它同时含页面观察词，会被下面的放行规则漏掉。
    if len(_COND.findall(src)) >= 2:
        return "E6", src
    # 整句没有可观测落点（「页面正常展示，可进行查询操作」）：必须放在**放行
    # 规则之前**——这类句子恰好含「展示/显示」，会被当成页面观察点放过去，
    # 而它其实是全批最坏的一类：读起来像断言，开发把功能改坏也照样"通过"。
    from core.generator.audit8_judge import degenerate

    if degenerate(src):
        return "E7", src
    # 观察到页面变化的句子一律放行——哪怕混了「模板填写完成」，断言层能抽到后半句。
    if _OBSERVE.search(src):
        return "", ""
    if _PAGE_NOUN.search(src[:12]):
        return "", ""
    # ① 数据准备：完结态 + 量化陈述，且整句不长（长句多半还夹带了别的意思）。
    if _PREP_DONE.search(src) and _COUNT.search(src) and len(src) <= 24:
        return "E4", src
    # ② 动作复述：整句动词开头、宾语是流程词、无任何结果描述。
    verb = _REPLAY_VERB.match(src)
    if verb and len(src) <= 16:
        rest = src[verb.end():].strip()
        if rest and _PROCESS_TAIL.match(rest):
            return "E5", src
    return "", ""


# ④ 空壳预期（E8）：整条用例的每一句都只声明「区域在 / 字段清单在」，不含值、状态、条数。
# 与 E4-E7 不同——它**按整条用例判**，不按单句判。理由：正常用例的首句常常就是
# 「进入页面，X 区域可见」，真值在后面；单句判会把好用例全打成缺陷（宁少报不误报）。

# 空壳句的三种写法：都是「只声明东西在」，没有值/状态/条数。
_SHELL = (
    re.compile(r"^页面进入「[^」]+」[，,]\s*「[^」]+」?(?:区域)?(?:可见|展示|显示)"),
    re.compile(r"「[^」]+」?(?:区域)?(?:可见|展示|显示)(?:以下\s*\d+\s*项)?[：:]"),
    re.compile(r"^(?:页面|区域)(?:展示|显示)(?:以下\s*\d+\s*项)?[：:]"),
)
# 去掉「可见以下 N 项」里的 N 再判数字：那个 N 是清单长度，不是页面结果值。
_LIST_LEN = re.compile(r"(?:可见|展示|显示)?(?:以下|如下)\s*\d+\s*(?:项|个|条)")
# 出现这些就不是空壳：否定、状态变化、一致性判断（都是可断真值）。
_SHELL_NEG = re.compile(r"不|未|置灰|禁用|报错|失败|刷新|新增|删除|变化|一致|排序|勾选")


def is_shell(text: str) -> bool:
    """单句是否空壳：只声明「区域在 / 字段清单在」，抽不出值、状态或条数。"""
    src = str(text or "").strip()
    if not src:
        return True
    if not any(p.search(src) for p in _SHELL):
        return False
    body = _LIST_LEN.sub("", src)
    if re.search(r"\d", body) or _SHELL_NEG.search(body):
        return False
    return True


def scan_shell(cases: list[dict]) -> dict:
    """整批扫空壳用例。返回 {count, total, cases, lines}。

    **只收「每一条预期句都是空壳」的用例**——它们能抓到的只有「区域整块消失 /
    字段名被改字 / 字段缺项」，抓不到值错、顺序错、状态错、联动错；而且现行的
    有效性核（V1-V9）会判它们「成立」，模块覆盖数是虚高的。有一条真值句的用例
    不进这里（那只是首句空壳，剩下的句子照常判）。
    """
    from core.ui.assertion_tokens import split_expect

    hits: list[dict] = []
    for case in cases or []:
        if not isinstance(case, dict):
            continue
        title = str(case.get("用例标题", "") or "")
        if re.match(r"^T-\d+", title):
            continue                       # 待澄清占位行：预期本就不是终稿
        lines = [x for x in split_expect(case.get("预期结果", "")) if str(x).strip()]
        if not lines or not all(is_shell(x) for x in lines):
            continue
        hits.append({"title": title[:40], "line": len(lines),
                     "text": str(lines[-1])[:48]})
    total = len(cases or [])
    lines = []
    if hits:
        lines.append(f"空壳预期 {len(hits)} 条（只验区域/字段清单在，不验值、状态、条数）："
                     f"缺陷捕获只剩「区域消失/字段改名」，建议补一条真值句或标「仅验呈现」")
        for it in hits[:5]:
            lines.append(f"  · {it['title']}「{it['text']}」")
    return {"count": len(hits), "total": total, "cases": hits[:10], "lines": lines}


def scan(cases: list[dict]) -> dict:
    """整批扫一遍。返回 {ok, total, hit, by_code, items, hints}。

    items 只留前 10 条给页面/工具输出——守卫的价值是「让作者知道往哪改」，
    列全量反而看不清模式。
    """
    from core.ui.assertion_tokens import split_expect

    items: list[dict] = []
    by_code: dict[str, int] = {}
    hit = 0
    for case in cases or []:
        if not isinstance(case, dict):
            continue
        title = str(case.get("用例标题", "") or "")
        if re.match(r"^T-\d+", title):
            continue                       # 待澄清占位行：预期本就不是终稿
        for i, line in enumerate(split_expect(case.get("预期结果", "")), start=1):
            code, src = judge(line)
            if not code:
                continue
            hit += 1
            by_code[code] = by_code.get(code, 0) + 1
            if len(items) < 10:
                items.append({"code": code, "title": title[:30],
                              "line": i, "text": src[:48],
                              "hint": HINTS[code]})
    return {"ok": not hit, "total": len(cases or []), "hit": hit,
            "by_code": by_code, "items": items,
            "lines": summary_lines(by_code, items)}


def summary_lines(by_code: dict[str, int], items: list[dict]) -> list[str]:
    """压成几行可读文本（门禁提醒、工具返回、页面提示三处共用一份）。"""
    if not by_code:
        return []
    parts = [f"{CODES[c].split('（')[0]} {n} 句" for c, n in sorted(by_code.items())
             if c in CODES]
    lines = ["预期表述待改（" + "、".join(parts) + "）：断言层翻不出可判定的点"]
    for it in items[:5]:
        lines.append(f"  · {it['title']} 第{it['line']}句「{it['text']}」"
                     f"→ {HINTS[it['code']]}")
    return lines
