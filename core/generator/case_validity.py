# -*- coding: utf-8 -*-
"""用例成立性判据：语言模式判执行/判定/覆盖，零业务词。"""
from __future__ import annotations
import calendar
import re
from collections import defaultdict
from datetime import date, timedelta
from difflib import SequenceMatcher
__all__ = ["judge", "judge_batch", "RULES", "_DANGLE", "_strip_tail", "missing_elems"]
_ACT = re.compile(
    r"点击|输入|选择|上传|下载|查看|读取|切换|打开|勾选|发起|修改|保持|记录|"
    r"准备|开启|尝试|拖动|观察|使用|进入|切回|分别|依次|将|填|全选|停留|退出|"
    r"重新|核对|确认|删除|计算|访问|登录|播放|暂停|勾选|双击|滚动|刷新|提交|"
    r"设置|定位到|定位|保存|前往|返回|另存|导出|导入|勾选|拖动|缩放|悬浮|数到|清空|等待|"
    r"选中|关闭|放大|缩小|录入|调整|展开|收起|重置|排序|绑定|复制|粘贴|"
    r"按[^，。；]{0,8}键|查询|搜索|筛选|解析|新增|加载|悬停|绘制|下钻|框选"
)
_LAND = re.compile(
    r"\d|「[^」]{1,40}」|【[^】]{1,20}】|"
    r"置灰|拦截|回显|禁用|无刷新|不出现|不显示|不自动|被拒绝|被清空|"
    r"可点击|不可点击|一致|可见|完整|正确|失败|成功|为空|空态|保持不变|无报错|无提示|"
    r"选中|标红|高亮|置灰|跳转|重定向|弹出|关闭|消失|刷新|显示|展示|呈现|进入|加载|通过|渲染|"
    r"返回|调用|打开|开启|发起|执行|触发|落库|写入|更新|跳转至|"
    r"受理|校验|抛出|出现|含|格式|生成|加快|加速|停住|排列|降序|升序|"
    r"保留|填入|填充|置为|清空|回填|"
    r"置顶|置底|排序|最上|最下|"
    r"提示|移动|停在|静止|复位|"
    r"≥|≤|=|条|行|项|次"
)
_UNDECIDABLE = re.compile(
    r"或第二次|或被|或给出|或返回|"
    r"若实际|若实现|若采用|两种实现|均合理|口径待|判定口径见|需产品确认|"
    r"见\s*Q\d|见澄清清单|以产品确认|待定|待澄清|"
    r"正常显示|合理展示|一切正常|功能正常|显示正常|适当|流畅|可能|大概"
)
_INTERNAL = re.compile(r"无内部溢出|无异常堆栈|内部截断|不卡死|无幽灵数据|内存无泄漏|线程安全")
_DANGLE = re.compile(
    r"(?:"
    r"变为|成为|更新为|设置为|变更为|修改为|调整为|标记为|置为|转为|改为|"
    r"升级为|降级为|切换为|转换为|解析为|编码为|替换为|拆分为|合并为|拆成|合并成|"
    r"跳转至|跳至|前往至|重定向至|滚动至|移动至|拖至|拉至|定位至|滑动至|"
    r"(?<!行|作|以|认|人)为|至"
    r")$"
)
_LIST_HAS = re.compile(
    r"(?:列表|结果区|表格)[^。，；\n]{0,10}(?:展示|显示)[^。，；\n]{0,6}(?:已绑定|已存在|该条|已有)")
_LIST_ZERO = re.compile(
    r"(?:列表|结果区|表格)[^。，；\n]{0,10}(?:显示|展示)[^。，；\n]{0,4}(?<!\d)(?:0|零)\s*[条行个]")
_REMOVE_ACT = re.compile(r"删除|解绑|解除|移除|清除|重置|作废|失效|停用")
_COUNT_PRE = re.compile(r"(?:\d{1,6})\s*(?:条|行|个|项)")
_ABS_COUNT = re.compile(
    r"(?:全部|共|总共|合计|总计|包含全部|显示全部|共计)\s*(\d{1,6})\s*(?:条|行|个|项)")
_DENIED_ACCOUNT = re.compile(
    r"(?:无|没有|缺少)[^，。；\n]{0,12}权限|未(?:获|被)?授权|无权限|非授权|"
    r"(?:无|没有)[^，。；\n]{0,8}角色")
_ALLOW_EXPECT = re.compile(
    r"正常打开|正常显示|正常展示|可执行|可操作|可点击|能进入|进入成功|打开成功|"
    r"操作成功|正常进入|展示正常|可见")
_DENY_EXPECT = re.compile(
    r"无权|权限不足|拦截|拒绝|禁止|不可|不能|不显示|隐藏|不展示|提示|403|无法|失败|"
    r"置灰|不可用|无权限")
_HARD_ELEMS = ("账号与角色", "数据起始状态", "入口路径")
def missing_elems(pre: str) -> list[str]:
    """前置条件缺哪几项硬要素（账号/数据/入口）。口径复用 pre_cond，不另造词表。
    单独成函数而不并进 judge：judge 的返回值是「成立/不成立」的布尔结论，所有
    调用方都按 `if bad:` 处理；要素缺失是提示性的，混进去会被当成阻塞。口径本身
    来自 pre_cond（标签行优先、无标签才全文搜），共享层不写任何项目事实。
    """
    try:
        from core.generator import pre_cond
        return [e for e in pre_cond._missing(pre) if e in _HARD_ELEMS]
    except Exception:  # noqa: BLE001  判不出来就不报，不让提示性判据炸掉判定
        return []
def _strip_tail(s: str) -> str:
    """去句末编号/标点/空白，便于句尾比对（不破坏正文语义）。"""
    return re.sub(r"[\s。；;，,、/]+$", "", str(s)).strip()
_COND_AS_STEP = re.compile(r"^(?:口径待|若|按「|当.{0,8}时|假设)")
_MIN_PRE = 6
_PUNCT = re.compile(r"[\s\W_]+")
_NUM = re.compile(r"^\s*\d{1,3}\s*[、.．)]\s*")
def _lines(text: str) -> list[str]:
    out = []
    for ln in str(text or "").splitlines():
        s = _NUM.sub("", ln).strip()
        if s:
            out.append(s)
    return out
_URL = re.compile(r"https?://|www\.")
_OP_VERB = re.compile(r"点击|输入|选择|上传|下载|提交|勾选|填|切换|查看|修改|删除|"
                      r"导出|导入|查询|保存|设置|拖|滚动|刷新|双击|发起|清空|全选")
def _url_only_case(steps: list[str]) -> bool:
    """整条用例的每一步都只是「访问某个 URL」：没有界面操作，执行人无动作可做。
    判据故意收得很窄（要求**每一步**都含 URL 且无操作动词），只为零误报：
    把 URL 写进前置、步骤里点按的用例不受影响；带登录/查询等动作的也不受影响。
    """
    if not steps:
        return False
    for s in steps:
        if not _URL.search(s):
            return False
        if _OP_VERB.search(_URL.sub("", s)):
            return False
    return True
def _key(case: dict) -> tuple[str]:
    """重复覆盖键 = 规范化后的完整标题（去掉【分类】前缀与空白）。
    只认「同一件事写了两遍」这一种零误报的重复：不同控件、不同非法等价类
    哪怕预期措辞一模一样（都是「被拦截」），也能各自发现各自的缺陷，不能算重复。
    早期版本用「页面+控件+输入类别」三元组，控件名把「正向」当成了控件，
    导致 78 条人工基线里 64 条被误判重复——判据自身没验就上线，比没有判据更糟。
    """
    t = re.sub(r"^【[^】]{1,6}】", "", str(case.get("用例标题") or "")).strip()
    return (str(case.get("模块") or ""), re.sub(r"\s+", "", t))
RULES = {
    "V1": "步骤与预期条数不等",
    "V2": "步骤里有一句没有可执行动作",
    "V3": "预期里有一句没有可观测落点",
    "V4": "预期含不唯一/待确认/未定口径表述",
    "V5": "预期含不可观测的内部状态",
    "V6": "以条件当操作（缺 HOW）",
    "V7": "前置条件未填写（空或占位）",
    "V8": "与另一条用例重复覆盖",
    "V9": "预期直接照抄需求原文",
    "V10": "预期含悬空断言（变更动词后缺目标态/宾语，无法判 PASS/FAIL）",
    "V11": "整条用例只有访问 URL，没有可执行操作（不是可执行场景）",
    "V12": "预期自相矛盾（既断言列表有既有记录，又断言列表 0 条）",
    "V13": "预期写死环境数据条数（前置条数与预期绝对条数不一致）",
    "V14": "权限盲区（无权限账号前置却预期可正常打开/执行）",
    "V15": "与需求硬约束冲突（角色权限/必填/日期/状态前置）",
    "V16": "控件类型或字段约束不匹配（按钮/枚举/虚构控件/非法枚举值）",
    "V17": "步骤含双分支（若…否则）但预期只有一个笼统结论，条件数不一致",
}
def judge(case: dict, requirement: str = "", project: str = "") -> list[str]:
    """单条用例 → 问题码列表；空列表表示成立。"""
    bad: list[str] = []
    steps = _lines(case.get("测试步骤"))
    expects = _lines(case.get("预期结果"))
    if _url_only_case(steps):
        bad.append("V11")
    if len(steps) != len(expects):
        bad.append("V1")
    for s in steps:
        if not _ACT.search(s):
            bad.append("V2")
        if _COND_AS_STEP.search(s) and not _ACT.search(_COND_AS_STEP.sub("", s)):
            bad.append("V6")
    for e in expects:
        if not _LAND.search(e):
            bad.append("V3")
        if _DANGLE.search(_strip_tail(e)):
            bad.append("V10")
        if _UNDECIDABLE.search(re.sub(r"「[^」]{1,60}」", "", e)):
            bad.append("V4")
        if _INTERNAL.search(e):
            bad.append("V5")
        if _COND_AS_STEP.search(e) and "后" not in e:
            bad.append("V6")
    _exp = "\n".join(expects)
    if (_LIST_HAS.search(_exp) and _LIST_ZERO.search(_exp)
            and not _REMOVE_ACT.search(str(case.get("测试步骤") or ""))):
        bad.append("V12")
    pre = str(case.get("前置条件") or "")
    pre_nums = {int(x) for x in re.findall(r"(\d{1,6})\s*(?:条|行|个|项)", pre)}
    for e in expects:
        for n in _ABS_COUNT.findall(e):
            if pre_nums and int(n) not in pre_nums:
                bad.append("V13")
                break
    if _DENIED_ACCOUNT.search(pre):
        expt = "\n".join(expects)
        if _ALLOW_EXPECT.search(expt) and not _DENY_EXPECT.search(expt):
            bad.append("V14")
    if len(_PUNCT.sub("", _NUM.sub("", pre))) < _MIN_PRE:
        bad.append("V7")
    if requirement:
        req_n = _mask_values(re.sub(r"\s+", "", requirement))
        for e in expects:
            prose = _strip_enum(_CITED.sub("", e))
            prose = _mask_values(prose)
            if len(prose) < 20:
                continue                      # 单句行为描述照需求写，是合法预期
            m = SequenceMatcher(None, prose, req_n, autojunk=False) \
                .find_longest_match(0, len(prose), 0, len(req_n))
            if m.size >= 18:
                bad.append("V9")
                break
    steps = str(case.get("测试步骤") or "")
    if "若" in steps and "否则" in steps:
        expt = "\n".join(expects)
        if not re.search(r"分别|对应|否则", expt) and len([e for e in expects if e.strip()]) < 2:
            bad.append("V17")
    try:
        from core.generator import validity_guards as _vg
        bad.extend(_vg.check(case, requirement, project).get("hard") or [])
    except Exception:  # noqa: BLE001  增强校验失败不挡主判定
        pass
    if requirement:
        try:
            bad.extend(_prd_rules(case, requirement))
        except Exception:  # noqa: BLE001  PRD 字段规则解析失败不挡主判定
            pass
    return sorted(set(bad))
_CITED = re.compile(r"「[^」]{1,60}」|\"[^\"\n]{1,60}\"|“[^”\n]{1,60}”")
_ENUM_ITEM = re.compile(r"[、，,]\s*[^\s、，,。；：]{1,8}(?=[、，,。；]|$)")
_VALUES = re.compile(
    r"\d{4}[-/年]\d{1,2}[-/月]\d{1,2}[日]?"
    r"|\d{1,2}:\d{2}(?::\d{2})?"
    r"|\d+(?:\.\d+)?"
)
def _mask_values(s: str) -> str:
    return _VALUES.sub("#", str(s or ""))
def _strip_enum(s: str) -> str:
    """剥掉短枚举项：反复把「、后跟 ≤8 字的项」折叠成分隔符，直到不再变化。"""
    prev = None
    while prev != s:
        prev = s
        s = _ENUM_ITEM.sub("、", s)
    return re.sub(r"[、，,]{2,}", "、", s)   # 折叠剥完后留下的连续分隔符
_FIELD_SEP = re.compile(r"[|｜]")
_DATE_PAT = re.compile(r"(20\d{2})[-/年](\d{1,2})(?:[-/月](\d{1,2})日?)?")
_SUCCESS = re.compile(r"【正向】|成功|生效中|有效|保存|提交|创建|新增")
_FAIL = re.compile(r"【异常】|【负向】|失败|拦截|拒绝|禁止|无权限|无权|不可|无法|不能|不显示|隐藏|置灰|校验不通过")
_WRITE = re.compile(r"新增|添加|修改|编辑|保存|提交|导入|上传|删除|解除|重新授权|批量重新授权|确认|审核|审批|启用|停用|开启|关闭|绑定|分配|撤销")
def _fields(requirement: str) -> list[tuple]:
    lines, out, i = str(requirement or "").splitlines(), [], 0
    while i < len(lines):
        if "|" not in lines[i]:
            i += 1
            continue
        block = []
        while i < len(lines) and "|" in lines[i]:
            block.append(lines[i])
            i += 1
        if len(block) < 2:
            continue
        hdr = [c.strip() for c in _FIELD_SEP.split(block[0].strip().strip("|"))]
        fi = next((j for j, h in enumerate(hdr) if "字段" in h), None)
        if fi is None:
            continue
        ci = lambda *keys: next((j for j, h in enumerate(hdr) if any(k in h for k in keys)), None)
        ri, ti, vi = ci("必填"), ci("类型"), ci("长度", "范围", "取值")
        di, ai = ci("默认"), ci("校验", "说明", "备注")
        for ln in block[2:]:
            cs = [c.strip() for c in _FIELD_SEP.split(ln.strip().strip("|"))]
            if fi >= len(cs) or not cs[fi] or cs[fi] in ("字段名", "—", "-"):
                continue
            at = lambda j: cs[j] if j is not None and j < len(cs) else ""
            name, tp, rg = cs[fi].strip("` "), at(ti), at(vi)
            vals = []
            if "枚举" in tp:
                vals = [x.strip(" `（）()—-") for x in re.split(r"[/、,，]", rg) if x.strip(" `（）()—-")]
            if len(vals) < 2 and re.fullmatch(r"[\u4e00-\u9fa5A-Za-z0-9]{1,6}/[\u4e00-\u9fa5A-Za-z0-9]{1,6}", tp):
                vals = tp.split("/")
            raw = at(ri)
            cond, need = "", raw.startswith("是") or raw == "必填"
            if not need and "必填" in raw:
                cond = raw.replace("必填", "").strip("（）() ")
                need = bool(cond)
            out.append((name, need, cond, tp, rg, at(ai), at(di), vals))
    return out
def _dates(s: str) -> list[date]:
    out = []
    for y, m, d in _DATE_PAT.findall(str(s or "")):
        try:
            out.append(date(int(y), int(m), int(d or 1)))
        except ValueError:
            pass
    return out
def _sub_months(d: date, n: int) -> date:
    y, m = divmod(d.month - 1 - n, 12)
    m += 1
    y += d.year
    return date(y, m, min(d.day, calendar.monthrange(y, m)[1]))
def _prd_rules(case: dict, requirement: str) -> list[str]:
    fields = _fields(requirement)
    if not fields:
        return []
    bad: list[str] = []
    title, pre = str(case.get("用例标题") or ""), str(case.get("前置条件") or "")
    steps, exp = str(case.get("测试步骤") or ""), str(case.get("预期结果") or "")
    text, full = pre + "\n" + steps, title + "\n" + pre + "\n" + steps + "\n" + exp
    positive = bool(_SUCCESS.search(full)) and not _FAIL.search(exp) and not title.startswith(("【异常】", "【负向】"))
    names = [f[0] for f in fields]
    has = lambda n: n in text or (n.startswith("是否") and n[2:] in text)
    if positive:
        for name, need, cond, tp, rg, rule, default, vals in fields:
            if need and not has(name) and not (cond and cond not in full):
                bad.append("V15")
                break
    for name, need, cond, tp, rg, rule, default, vals in fields:
        if not vals:
            continue
        esc = re.escape(name)
        if re.search(rf"(?:在|向)?[「\"“]?{esc}[」\"”]?\s*(?:输入框|文本框)?\s*(?:中|内|里)?\s*(?:输入|填写|键入|粘贴|录入)", steps) \
                or re.search(rf"(?:输入|填写|键入|粘贴|录入)\s*[「\"“]?{esc}", steps):
            bad.append("V16")
        if positive:
            pat = re.compile(rf"[「\"“]?{esc}[」\"”]?\s*(?:为|选择为|设置为|显示为|展示为|：|:|=)\s*[「\"“]?([^」\"”\s，。；;、]+)")
            for v in pat.findall(full):
                v = v.strip("「」\"“”'` ")
                if v and v not in vals and not any(x in v for x in ("字段", "下拉", "输入", "选择", "选项", "如下", "正确")):
                    bad.append("V16")
                    break
    dates, today = _dates(text), date.today()
    for name, need, cond, tp, rg, rule, default, vals in fields:
        if "日期" not in tp and "时间" not in tp:
            continue
        rowtext = " ".join(str(x) for x in (name, tp, rg, rule, default))
        cutoff = None
        m = re.search(r"当前\s*[-−]\s*(\d+)\s*个?(?:日历)?(月|天|年)", rowtext)
        if m:
            n, unit = int(m.group(1)), m.group(2)
            cutoff = _sub_months(today, n * 12) if unit == "年" else (
                _sub_months(today, n) if unit == "月" else today - timedelta(days=n))
        elif re.search(r"(?:不早于|≥|>=)\s*当前|当前之后|开始[^。；]*当前", rowtext):
            cutoff = today
        if name in full and cutoff and any(d < cutoff for d in dates):
            bad.append("V15")
        if name in full and re.search(r"截止|结束|到期", name) and positive and any(d < today for d in dates):
            bad.append("V15")
        if name in full and re.search(r"开始|起始", name) and "当前" in rowtext and positive and any(d < today for d in dates):
            bad.append("V15")
    for name, need, cond, tp, rg, rule, default, vals in fields:
        if not vals or not ("状态" in name or any(re.search(r"生效|失效|解除|启用|停用|关闭|开启", v) for v in vals)):
            continue
        old = [v for v in vals if v in pre]
        new = [v for v in vals if v in exp]
        if old and new and not set(old) & set(new) and not re.search(r"变为|更新为|改为|转为|恢复为|置为|切换为", exp) and not _WRITE.search(steps):
            bad.append("V15")
    if names:
        cand = []
        for m in re.finditer(r"「([^」]{1,40})」(?:输入框|文本框|下拉框|文本域|多选框|勾选框|搜索框)|(?:输入框|文本框|下拉框|文本域|多选框|勾选框|搜索框)「([^」]{1,40})」", steps):
            cand.extend([g for g in m.groups() if g])
        for m in re.finditer(r"「([^」]{1,40})(?:输入框|文本框|下拉框|文本域|多选框|勾选框|搜索框)」", steps):
            cand.append(m.group(1))
        for n in cand:
            n = re.sub(r"(?:输入框|文本框|下拉框|文本域|多选框|勾选框|搜索框)$", "", n).strip()
            if not n or any(n in k or k in n for k in names):
                continue
            if re.search(rf"{re.escape(n)}[^。\n]{{0,8}}(?:输入框|文本框|下拉框|文本域|多选框|勾选框|搜索框)|(?:输入框|文本框|下拉框|文本域|多选框|勾选框|搜索框)[^。\n]{{0,8}}{re.escape(n)}", requirement):
                continue
            bad.append("V16")
            break
    return bad
def _bigrams(text: str) -> set[str]:
    t = re.sub(r"[^\u4e00-\u9fa5A-Za-z0-9]", "", str(text or ""))
    return {t[i:i + 2] for i in range(len(t) - 1)}
def judge_batch(cases: list[dict], requirement: str = "",
                project: str = "") -> dict:
    """整批判定；返回逐条问题 + 按规则统计 + 重复组 + 模糊提示。"""
    detail: list[dict] = []
    groups: dict[tuple, list[str]] = defaultdict(list)
    wand: list[dict] = []
    for c in cases or []:
        cid = str(c.get("用例编号") or c.get("用例标题") or "?")
        groups[_key(c)].append(cid)
        bad = judge(c, requirement, project)
        detail.append({"id": cid, "title": str(c.get("用例标题") or ""),
                       "rules": bad})
        try:
            from core.generator import validity_guards as _vg
            for r, note in _vg.warnings(c, requirement, project):
                wand.append({"id": cid, "rule": r, "note": note})
        except Exception:  # noqa: BLE001 成立性补充校验失败按无额外坏码处理
            pass
    dup = {k: v for k, v in groups.items() if len(v) > 1}
    dup_ids = {cid for ids in dup.values() for cid in ids}
    for d in detail:
        if d["id"] in dup_ids and "V8" not in d["rules"]:
            d["rules"] = sorted(set(d["rules"] + ["V8"]))
    by_rule: dict[str, int] = defaultdict(int)
    for d in detail:
        for r in d["rules"]:
            by_rule[r] += 1
    bad_rows = [d for d in detail if d["rules"]]
    return {
        "total": len(detail),
        "valid": len(detail) - len(bad_rows),
        "invalid": len(bad_rows),
        "by_rule": dict(sorted(by_rule.items())),
        "duplicate_groups": len(dup),
        "details": bad_rows,
        "rules": RULES,
        "warnings": {r: sum(1 for w in wand if w["rule"] == r)
                     for r in sorted({w["rule"] for w in wand})},
        "warning_details": wand,
    }
