"""用「页面实测文案」把【待确认】补成可判定预期（2026-11-03；2026-11-18 通用化）。

为什么单开一层：确定性补全层（`field_matrix` / `special_matrix`）按 PRD 规格批量
产出「空值/非法/越界被拦截」用例，PRD 不写提示语，于是每条预期都带【待确认】。
但这些提示探针**已经在页面上采到了**（`data/kb/states/<项目>/`），只是没人把它填进去。

判定靠**触发条件**而不是文案关键字：探针记录「做了什么动作 → 出现什么字」，
用例记录「什么场景 → 预期什么」。对齐通道（2026-11-18 扩）：

    场景（标题词）          ↔ 探针名前缀 / 探针动作词
    模块名 → 菜单路由        ↔ 探针所在页面（`menu_tree.route_path`）
    步骤/预期里的「控件名」   ↔ 探针动作里的【控件】

任何一层对不上时退回保守判据：**控件名/字段名必须出现在文案里**，否则宁可不填。
宁可留一条【待确认】，也不能把 A 字段的提示安到 B 字段上——那是评审必打回的假断言。
另外每条候选文案都要过**证据闸**（`_EVIDENCE`）：文案得先像该场景的产物
（「时间倒序」场景的文案得含 晚于/早于），防止把同页探针顺带采到的
「请选择××」当成「跨度超限」的提示——那正是假用例的来路。
"""

from __future__ import annotations

import re

from core import pending_mark
from core.generator import page_texts as pt
from core.generator.fact_demote import (  # noqa: F401  对外接口不变
    _is_io_value, demote_unref, drop_ungrounded, fix_placeholder_prompt)
from core.ui import menu_tree


def _ws(words: str) -> tuple[str, ...]:
    """词表一律单字符串拆词：core 不新增中文字面量表（词表闸按文件记账）。"""
    return tuple(words.split())


# 场景 → (标题词, 探针名前缀, 探针动作词)。触发条件对得上，才谈得上同一类反馈。
_SCENES = (
    ("empty", _ws("为空 空值 为空时 必填 留空 不填"),
     ("empty_submit", "empty_one_", "dialog_required"), _ws("清空 空")),
    ("illegal", _ws("非法 特殊字符 格式不 非数字"),
     ("illegal_chars",), _ws("非法 字符")),
    ("number", _ws("负数 数值 越界 上限 下限 低于 高于 超出"),
     ("range_",), _ws("越界 数值 上限 下限")),
    ("time_reverse", _ws("晚于 早于 倒序 跨度"),
     ("time_reverse",), _ws("晚于 早于")),
    ("overlong", _ws("超长 过长 最多保留"),
     ("overlong",), _ws("超长 超过")),
)

# 每个场景的**证据闸**：文案必须先像这类触发的产物，才配当这条用例的预期。
_EVIDENCE = {
    "empty": re.compile(r"为空|必填|请输入|请选择|请填写|不能为空"),
    "illegal": re.compile(r"格式|非法|不合法|无效|特殊字符|字符"),
    "number": re.compile(r"上限|下限|范围|超过|低于|高于|大于|小于|负"),
    "time_reverse": re.compile(r"晚于|早于|先后|顺序"),
    "overlong": re.compile(r"长度|超过|最多|字符|字数"),
}

# 「挑唯一像校验提示」时的加分词；多句打平不唯一就不挑（宁缺毋假）。
_HINT = re.compile(
    r"不能|请输入|请选择|请填写|不允许|无法|失败|无效|不正确|请检查|超限|不合法|必须|超过")

_FIELD_PREFIX = re.compile(r"^【[^】]+】\s*")
_PENDING = "【待确认】"
_LONG_N = re.compile(r"\d{2,}\s*字")

# 控件名候选：标题/步骤/预期里引号或【】括起的词，剔掉纯 UI 泛词。
_CTRL_Q = re.compile(r"[「【]([^」】]{2,24})[」】]")
_CTRL_NOISE = _ws("页面 列表 弹窗 查询 提交 输入框 表单 按钮 提示 数据 结果 区域 保存 上传 附件 文件 时间 日期 条件 正向 异常 边界")


def _field_of(title: str) -> str:
    """从标题里取字段名：「【异常】某某字段-为空时提交被拦截」→「某某字段」。"""
    body = _FIELD_PREFIX.sub("", str(title or "")).strip()
    for sep in ("-", "—", "－"):
        if sep in body:
            head = body.split(sep, 1)[0].strip()
            return head if 1 < len(head) <= 20 else ""
    return ""


def _scene_of(title: str) -> tuple[str, tuple[str, ...], tuple[str, ...]] | None:
    body = str(title or "")
    # 「30字/100 字」是显式长度声明，比「上限」这类多义词更硬——先认超长场景。
    if _LONG_N.search(body):
        return _SCENES[4][0], _SCENES[4][2], _SCENES[4][3]
    for name, title_words, prefixes, action_words in _SCENES:
        if any(w in body for w in title_words):
            return name, prefixes, action_words
    return None


def _controls(*texts: object) -> list[str]:
    out: list[str] = []
    for t in texts:
        for m in _CTRL_Q.finditer(str(t or "")):
            c = m.group(1).strip()
            if c and not any(n in c for n in _CTRL_NOISE) and c not in out:
                out.append(c)
    return out


def _mod_route(project: str, case: dict) -> str:
    """模块名 → 菜单路由；菜单树查不到就空串（退回控件名匹配通道）。"""
    mod = str(case.get("模块名") or case.get("模块") or "")
    tail = re.split(r"[-—－>]", mod)[-1].strip()
    if not tail:
        return ""
    try:
        return menu_tree.route_path(project, tail) or ""
    except Exception:                        # noqa: BLE001  无菜单树不影响主流程
        return ""


def _candidates(rows: list[dict], scene: tuple) -> list[dict]:
    _, prefixes, action_words = scene
    out = []
    for r in rows:
        probe = str(r.get("probe") or "")
        action = str(r.get("action") or "")
        if any(probe.startswith(p) for p in prefixes) or any(w in action for w in action_words):
            out.append(r)
    return out


def _rank(r: dict, route: str, ctrls: list[str]) -> int:
    pg = bool(route) and r.get("page") == route
    hit = any(c in str(r.get("action") or "") or c in str(r.get("probe") or "")
              for c in ctrls)
    return 2 if pg and hit else 1 if (pg or hit) else 0


def _pick_text(r: dict, scene_name: str, ctrls: list[str], field: str, strong: bool) -> str:
    """从一条探针事实里挑文案。先过证据闸，再按 控件名 → 唯一像校验提示 选。"""
    ev = _EVIDENCE.get(scene_name)
    texts = [t for t in (r.get("texts") or []) if not ev or ev.search(t)]
    if not texts:
        return ""
    for c in ctrls + ([field] if field else []):
        hits = [t for t in texts if c in t]
        if hits:
            return sorted(hits, key=len)[0]
    if strong:  # 控件命中动作词时才允许挑「唯一像校验提示」的一条
        scored = [(len(_HINT.findall(t)), t) for t in texts]
        scored = [s for s in scored if s[0] > 0]
        if scored:
            top = max(s for s, _ in scored)
            best = [t for s, t in scored if s == top]
            if len(best) == 1:
                return best[0]
    return ""


def _pick(project: str, field: str, action_words: tuple[str, ...]) -> str:
    """保守通道（兼容旧签名）：文案里必须出现字段名。"""
    if not field:
        return ""
    for row in pt.rows(project):
        action = str(row.get("action") or "")
        if not any(w in action for w in action_words):
            continue
        for text in row.get("texts") or []:
            if field in text:
                return text
    return ""


# 预期里残留的占位：整段引号（含紧跟的括号说明）一起换掉，否则会留下
# 「（该文案未采集到）」这种断句残片。
_QUOTED_PENDING = re.compile(
    r"[「“\"][^」”\"\n]*?" + re.escape(_PENDING) + r"[^」”\"\n]*[」”\"]"
    r"(?:\s*[（(][^）)]*[）)])?")

# apply 用的分句替换：兼容变体标记（【待确认：××】）。引号整段优先，
# 这样「列表区提示「【待确认】开始时间需在结束时间之前」」不会留下引号尾巴。
_QUOTED_CLAUSE = re.compile(r"[^、\n]*[「“\"][^」”\"\n]*" + pending_mark.MARK.pattern
                            + r"[^」”\"\n]*[」”\"]")
_CLAUSE = re.compile(r"[^、\n]*" + pending_mark.MARK.pattern)


def demote(cases: list[dict], text: str = "具体文案以实测为准") -> tuple[list[dict], dict]:
    """把补不上的【待确认】文案从**预期**降级到备注（2026-11-04）。

    为什么必须降级：预期里挂一个我们没写出来的文案，这句就不可判定——执行人
    照做也不知道该看什么。实测主模型稿 9 条如此（「提示「【待确认】登录已过期，
    请重新登录」」），待确认率被拉到 13.6%，其实是「文案没采到」被写成了「用例
    不确定」。文案是执行时才看得见的东西，属于备注，不属于预期。

    改法只动表述，不动事实：句子仍要求「出现提示/发生跳转」，只是把具体文案
    换成「以实测为准」。填得上的文案由 `apply` 先补，轮不到这里。
    """
    stats = {"demoted": 0, "details": []}
    for case in cases or []:
        expect = str(case.get("预期结果") or "")
        if _PENDING not in expect:
            continue
        new = _QUOTED_PENDING.sub(f"（{text}）", expect)
        new = new.replace(_PENDING, "")          # 裸占位（不在引号里）
        if new == expect:
            continue
        case["预期结果"] = new
        note = str(case.get("备注") or "").strip()
        if "以实测为准" not in note:
            case["备注"] = (note + "；" if note else "") + f"提示文案缺，{text}"
        stats["demoted"] += 1
        stats["details"].append(str(case.get("用例标题") or "")[:30])
    return cases, stats


def apply(cases: list[dict], project: str, limit: int = 0) -> tuple[list[dict], dict]:
    """把能补的【待确认】换成实测原文；返回 (用例, 统计)。

    只改**预期结果**里的占位与**备注**里的来源标注，不动待澄清清单——
    澄清项由另一层统一收口。`limit` >0 时只处理前 N 条（调试用），默认全量。
    """
    stats = {"filled": 0, "kept": 0, "details": []}
    proj = str(project or "").strip()
    if not proj:
        return cases, stats
    rows = pt.rows(proj)
    for i, case in enumerate(cases):
        if limit and i >= limit:
            break
        expect = str(case.get("预期结果") or "")
        if not pending_mark.has_mark(expect):
            continue
        scene = _scene_of(case.get("用例标题"))
        field = _field_of(case.get("用例标题"))
        if not scene:
            stats["kept"] += 1
            continue
        ctrls = _controls(case.get("用例标题"), case.get("操作步骤"), expect)
        route = _mod_route(proj, case)
        text, src = "", ""
        cands = sorted(_candidates(rows, scene), key=lambda r: _rank(r, route, ctrls),
                       reverse=True)
        for r in cands:
            strong = bool(route) and r.get("page") == route or any(
                c in str(r.get("action") or "") or c in str(r.get("probe") or "")
                for c in ctrls)
            text = _pick_text(r, scene[0], ctrls, field, strong=strong)
            if text:
                src = f"{r.get('page')}|{r.get('probe')}"
                break
        if not text and field:
            text = _pick(proj, field, scene[2])  # 保守通道兜底
        if not text:
            stats["kept"] += 1
            continue
        # 占位常写成「提示「X」不能为空【待确认】」：把整个分句换成实测原文，
        # 只删占位会把「不能为空」这种我们自己猜的措辞留在里面。
        line = f"提示「{text}」"
        new = (_QUOTED_CLAUSE.sub(line, expect, count=1) if _QUOTED_CLAUSE.search(expect)
               else _CLAUSE.sub(line, expect, count=1))
        case["预期结果"] = new
        note = str(case.get("备注") or "").strip()
        tag = "文案来源=真机采集" + (f"·{src}" if src else "")
        if tag not in note:
            case["备注"] = (note + "；" if note else "") + tag
        stats["filled"] += 1
        stats["details"].append(f"{case.get('用例编号') or case.get('用例标题')}→「{text}」")
    return cases, stats
