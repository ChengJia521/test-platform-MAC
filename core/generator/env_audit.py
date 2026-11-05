"""环境符合度核对（方案 2）：用例产出后，对照环境侦察数据核对取值与可消除待确认。

为什么单独一层：注入（page_facts_ctx）解决「下次生成直接写对」，核对解决
「这批已经写出来的用例，取值对不对环境的事实」——两层合起来才闭环。
核对是**报告不是改写**：发现取值越界只报出位置让人确认，不自动改用例正文
（改写业务内容越权，且有把正确用例改错的风险）。

核对什么（全部语言模式，不认业务词）：
1. 枚举资源：侦察表里采过 options 的 select-container 字段；
2. 取值越界：用例文本出现「字段」引用、且字段名后紧跟「取值」引号词
   （对应「将「F」设置为「v」」/「选择「F」…「v」」句式），v 不在枚举里报出；
3. 可消除待确认：含【待确认】且引用了某枚举字段的用例——下次注入后可消除。

零侦察项目返回 recon=False，summary 说明「先跑环境侦察」，不报任何越界
（没有事实就没有资格判别人错）。
"""

from __future__ import annotations

import re

from core.generator.page_facts_ctx import load_enum_fields

# 「字段名后紧跟取值」的核对窗口：只看字段引用后面这一小段，越界误报率最低。
_VALUE_WINDOW = 40
_QUOTED = re.compile(r"「([^」]{1,20})」")
# 裸值接续：字段后「动词前缀 + 到连接词/标点为止的短值」。动词前缀来自真机
# 归档用例的引导写法（为甲值 / 显示甲值 / 仍为甲值 / 选择字段甲甲值）。
# 无动词前缀的裸接续只认 ≤4 字符（枚举值普遍短，长串是句子残渣）。
_VALUE_BARE = re.compile(
    r"^((?:为|设为|设置成|设成|选为|选择|显示|展示|仍为|变为|变成)?)\s*"
    r"([^，。；、！？\n「」]{1,10}?)"
    r"\s*(?=并|后|再|且|然后|之后|，|。|；|！|？|\s|$)")
_NO_VERB_MAX = 4          # 无动词引导的裸值长度上限
# 通用 UI 构件词：被窗口捕获时是句子成分不是取值（语言模式，非业务词）。
_STOP_GENERAL = {"控件", "按钮", "输入框", "下拉框", "页面", "面板", "弹窗",
                 "标签", "列表", "表格", "图标", "选项", "默认值", "条件",
                 "失败原因", "提示信息"}
# 名词后缀（与 page_evidence._PAGE_NOUN 同一思路的构件名）：以这些结尾的
# 捕获串是「页面/构件名」不是取值。
_NOUN_SUFFIX = ("页面", "面板", "弹窗", "列表", "详情", "中心", "区域",
                "按钮", "控件", "标签", "入口", "栏")
# 状态反馈话术（与 page_evidence._STATUS_HINT 同源）：是结果描述不是取值。
# 「可见/不可见/隐藏」是**呈现态**不是取值域成员——下拉选项不会叫「可见」，
# 它挂在句子末尾（「…「某字段」可见」），窗口里会被当成裸值捕获。
_STATUS_HINT = ("成功", "失败", "完成", "生效", "已保存", "已提交", "超时",
                "可见", "不可见", "隐藏", "置灰", "禁用", "反显")
# 句子残渣：无动词引导的裸值里带结构助词/连词，说明捕获的是半句话不是值
# （实测「…与「某字段」的**记录**」被当成取值）。
_SENTENCE_PARTICLE = "的了地得与和或中上下"
# 空值场景不是枚举取值（清空/置空对下拉是合法操作），不报越界。
_EMPTY_VALS = {"空", "空值", "空串", "无", "为空"}
_PENDING = "待确认"

__all__ = ["audit", "summary", "warning_lines", "snapshot_line",
           "snapshot"]


def snapshot(project: str) -> dict:
    """侦察快照时效：{at, oldest, pages, expired, ttl_txt}。

    为什么要单独算：核对结论的可信度等于快照的可信度。环境改版后再拿旧快照
    核对，结论会变成「假通过/假越界」——报告必须自己交代基于哪天的数据。
    读 selector_map 的 `_meta`（recon_at/ttl_days），不猜任何业务语义。
    """
    try:
        from core.ui import selector_map as _sm
        _table, metas = _sm.load_project(project or "")
    except Exception:                        # noqa: BLE001  侦察坏了不拦报告
        return {}
    rows = [m for m in metas if isinstance(m, dict)
            and str(m.get("recon_at") or "").strip()]
    if not rows:
        return {}
    stamps = sorted(str(m.get("recon_at")).strip() for m in rows)
    expired = sum(1 for m in rows if _sm.is_expired(m))
    ttl = rows[0].get("ttl_days")
    ttl = f"{float(ttl):g}" if isinstance(ttl, (int, float)) else ""
    return {"at": stamps[-1], "oldest": stamps[0], "pages": len(rows),
            "expired": expired, "ttl": ttl}


def snapshot_line(res: dict) -> str:
    """快照时效行；没采过侦察返回空串（调用方据此不写这一行）。"""
    s = res.get("snapshot") or {}
    if not s:
        return ""
    span = s["at"] if s["at"] == s["oldest"] else f"{s['oldest']} ~ {s['at']}"
    tail = f"，{s['pages']} 页"
    if s["expired"]:
        tail += (f"，其中 {s['expired']} 页超过 {s['ttl'] or '设定'} 天有效期"
                 "——结论仅供参考，建议重跑环境侦察")
    elif s["ttl"]:
        tail += f"，{s['ttl']} 天内"
    return f"{span}{tail}"



def _copy_audit(cases: list[dict], project: str, known: set[str],
                opts: set[str]) -> dict:
    """文案核对转发（懒导入，保持 env_audit 单独可用）。"""
    from core.generator import env_copy_audit as _ca
    return _ca.audit(cases, project, known, opts)


def _copy_tail(copy: dict) -> str:
    """copy 子报告拼进总 summary 的尾巴（无待改项返回空串）。"""
    n = len(copy["vague"]) + len(copy["promo"]) + len(copy["success_only"])
    if not n:
        return ""
    return f"预期可判定性待改 {n} 处"


def _blob(case: dict) -> str:
    return " ".join(str(case.get(k) or "") for k in
                    ("用例标题", "测试步骤", "预期结果"))


def _known_names(project: str) -> set[str]:
    """侦察表条目名/页签名 + 环境档案里的角色/数据集/依赖名。

    捕获值命中它们就是句子成分，不是取值（真机误报取证：字段名后跟的是
    「其他字段/页签/角色名」时不算越界）。档案名并入的理由：用例写
    「以管理员角色登录」时，字段窗口里捕获到的角色名同样不是枚举取值。
    """
    out: set[str] = set()
    try:
        from core.ui import selector_map as _sm
        table, _metas = _sm.load_project(project or "")
    except Exception:                        # noqa: BLE001
        table = {}
    for k, e in (table or {}).items():
        if isinstance(e, dict):
            out.add(_norm_val(str(k).split("@")[0].lstrip("*+·•- ")))
            if e.get("name"):
                out.add(_norm_val(str(e["name"])))
    try:
        from core.generator import env_profile as _ep
        out.update(_norm_val(n) for n in _ep.known_names(project or ""))
    except Exception:                        # noqa: BLE001  档案坏了不影响核对
        pass
    out.discard("")
    return out


# 取值前导动词：捕获串带这些前缀时迭代剥掉（「填甲值」「仍为甲值」的真值在后面）。
# 全部是通用动词，不是业务词。
_LEAD_VERBS = ("仍为", "变为", "变成", "设为", "设置成", "设成", "选为",
               "设置", "选择", "显示", "展示", "填入", "填写", "填",
               "输入", "为", "成")
# 负向场景前缀（「未选择」「空展示」）：是场景描述不是取值，宁少报。
_NEG_PREFIX = ("未", "空", "非")


def _norm_val(v: str) -> str:
    """取值归一：剥引号空白、剥尾括号（半角/全角——侦察表两种都出现过）、
    迭代剥前导动词。"""
    v = str(v).strip("「」 ").strip()
    v = re.sub(r"[（(][^）)]*[）)]$", "", v)
    changed = True
    while changed and v:
        changed = False
        for w in _LEAD_VERBS:
            if v.startswith(w) and len(v) > len(w):
                v = v[len(w):]
                changed = True
                break
    return v


def audit(cases: list[dict], project: str) -> dict:
    """一批用例 × 环境侦察数据 → 符合度报告。

    返回 {recon, enum_fields, referenced_cases, pending_resolvable,
    off_enum: [{field, value, title}], copy: 文案核对子报告, summary}。
    """
    fields = load_enum_fields(project)
    res: dict = {"recon": bool(fields), "enum_fields": len(fields),
                 "referenced_cases": 0, "pending_resolvable": 0,
                 "off_enum": [], "copy": None, "summary": "",
                 "snapshot": snapshot(project)}
    if not fields:
        # 零侦察：取值核对没有事实可依，跳过；文案核对的可判定性块不依赖
        # 环境，照常跑（否则零配置项目整份报告只剩空白，违背任务目标）。
        # 零侦察时仍要带上环境档案里的角色/数据集名（否则话术核对会误报）
        res["copy"] = _copy_audit(cases, project, _known_names(project), set())
        base = "未侦察（取值/话术未核对；先跑环境侦察可消除枚举/文案待确认）"
        extra = _copy_tail(res["copy"])
        res["summary"] = f"{base}{'；' + extra if extra else ''}"
        return res
    names = set(fields)
    known = _known_names(project) | names
    for case in cases:
        blob = _blob(case)
        title = str(case.get("用例标题") or "")
        # 引用判定：引号字段名或裸字段名都认（真实归档用例两种写法并存，
        # 2026-11-01 取证：「选择「字段甲」为甲值」与「选择字段甲甲值」两类句式）。
        hits = [f for f in sorted(names, key=len, reverse=True)
                if f in blob]
        if hits:
            res["referenced_cases"] += 1
        if _PENDING in blob and hits:
            res["pending_resolvable"] += 1
        for f in hits:
            opts = set(fields[f])
            for m in re.finditer(re.escape(f), blob):
                # 取值窗口**不跨行**：步骤与预期都是「1、…」一行一条，取值只可能
                # 写在与字段名同一行。跨行取会把下一行的值算成本字段的取值
                # （实测 5 处「待核对」全部是这样来的：某条预期写「仅展示甲字段
                # 与乙字段」，下一行「甲字段显示「某值」」的值被算成 乙字段=某值）。
                le = blob.find("\n", m.end())
                window = blob[m.end():min(le if le >= 0 else len(blob),
                                          m.end() + _VALUE_WINDOW)]
                cands = [(v, True) for v in _QUOTED.findall(window)]
                # 引号字段名后先剥掉闭引号再找裸值（「字段」为甲值 → 窗口以」开头）
                bare = _VALUE_BARE.match(window.lstrip("」 \n"))
                if bare and bare.group(2).strip():
                    # 无动词引导的裸接续只认短值（长串是句子残渣）
                    if bare.group(1) or len(bare.group(2).strip()) <= _NO_VERB_MAX:
                        cands.append((bare.group(2).strip(), bool(bare.group(1))))
                for v0, has_verb in cands:
                    v = _norm_val(v0)
                    # 跳过规则（宁少报不误报，全部语言模式）：
                    # 结构字符/概念词尾/负向场景前缀 → 句子成分不是取值；
                    # 捕获串**包含**任一枚举值或已知名 → 取的其实是那个词。
                    if (not v or v == f or v in opts or v in known
                            or v in _STOP_GENERAL or v in _EMPTY_VALS
                            or v.startswith(_NEG_PREFIX) or v.endswith("空")
                            or v.endswith("值") or v.endswith(_NOUN_SUFFIX)
                            or any(s in v for s in _STATUS_HINT)
                            # 无动词引导还带助词/连词 → 半句话（「…的**记录**」）
                            or (not has_verb
                                and any(ch in v for ch in _SENTENCE_PARTICLE))
                            or any(ch in v for ch in "+→：")
                            or any(o in v for o in opts)
                            or any(k in v for k in known if len(k) >= 2)
                            or any(v in k for k in known if len(k) > len(v))):
                        continue
                    res["off_enum"].append(
                        {"field": f, "value": v, "title": title})
    res["off_enum"] = _dedup(res["off_enum"])
    all_opts = {o for vs in fields.values() for o in vs}
    res["copy"] = _copy_audit(cases, project, known, all_opts)
    res["summary"] = (
        f"侦察含 {len(fields)} 个枚举字段；本批 {res['referenced_cases']} 条引用，"
        f"{res['pending_resolvable']} 条含可消除的待确认；取值待人工核对 "
        f"{len(res['off_enum'])} 处")
    tail = _copy_tail(res["copy"])
    if tail:
        res["summary"] += f"；{tail}"
    return res


def _dedup(rows: list[dict]) -> list[dict]:
    """同字段同取值只报第一处（不同用例重复引用不算新问题）。"""
    seen: set[tuple[str, str]] = set()
    out: list[dict] = []
    for r in rows:
        k = (r["field"], r["value"])
        if k not in seen:
            seen.add(k)
            out.append(r)
    return out


def summary(res: dict) -> str:
    return str(res.get("summary") or "")


def warning_lines(res: dict, limit: int = 5) -> list[str]:
    """待核对明细行（自检表/进度日志用）：抽取有句法模糊性，措辞是「请人工核对」
    而不是「越界」——报告只缩小范围，结论由人下。"""
    out: list[str] = []
    for r in res.get("off_enum") or []:
        if len(out) >= limit:
            out.append(f"…另有 {len(res['off_enum']) - limit} 处未逐条列出")
            break
        title = str(r.get("title") or "")[:24]
        out.append(f"「{r['field']}」的取值「{r['value']}」未命中环境枚举，"
                   "请人工核对" + (f"（用例《{title}》）" if title else ""))
    copy = res.get("copy") or {}
    if copy:
        room = limit - len(out)
        if room > 0:
            out.extend(_copy_lines(copy, room))
    return out


def _copy_lines(copy: dict, limit: int) -> list[str]:
    """文案核对明细行转发（懒导入）。"""
    from core.generator import env_copy_audit as _ca
    return _ca.lines(copy, limit)
