# -*- coding: utf-8 -*-
"""跨来源语义判重：同一场景的用例只留一条（2026-12-09）。

与 `case_dedup` 的分工：那边只删**归一标题完全相同**的行，同场景不同措辞一律
宁留不删。实测后果是：页面级用例与链路用例讲同一件事（同一辆「测试勿动」车
绑定成功、拒绝类场景被重复判定），标题与字段名全不同，两条都
留着——评审看到同一辆车被绑了三次。

判据只看结构，不认业务字段名：
    对象  = 用例里出现的**真实字段名**（页面控件名或业务字段名这类具体名词，
            而不是取值）；链路用例不写具体取值时靠它对齐页面级用例
    动作+判定 = 动作前 3 字 + 判定词集合（绑定成功/被拦截/待授权…）
同一动作下，两条用例的对象有交集、且判定集合有交集 → 同一场景。
链路用例覆盖同一场景时，页面级用例有逐步操作、更能执行，保留页面级、删链路。

为什么可以删、而 `case_dedup` 不敢删：那边是**流内**去重，删掉就没了；这里只
删链路一侧的重复场景（执行步骤由对应的页面级用例承担），每删一条都进日志，
写清「跟哪条重复」，可人工复核后加回。字段名一个都取不到的链路用例不参与
判重——判不准就不删。
"""

from __future__ import annotations

import re

__all__ = ["scene_key", "drop_chain_duplicates", "summary", "review_duplicates",
           "scene_sim", "semantic_dup",
           "set_covered"]

_PREFIX = re.compile(r"^【(正向|异常|边界)】")
_RESULT = re.compile(r"(?:成功|失败|被拦截|被拒绝|被阻止|后|时|并|且|只|仅|变为|显示|更新)")
_VERDICT = re.compile(
    r"(?:绑定成功|已绑定|未绑定|待授权|未授权|已失效|失效|生效|拒绝|被拦截|解除|"
    r"重置|清空|关闭|保持打开|置灰|不可编辑|跳转|条数为\s*\d+|不显示|不再显示)")
# 控件类型词：字段名后面常跟它，或字段名本身就是带科室类后缀的名词
_CTRL_WORD = ("输入框 下拉框 文本框 选择器 复选框 单选框 按钮 页签 列表 字段 面板 弹窗 "
              "号码 代号 编号 状态 类型 颜色 名称 标题 主体 资产 协议 授权 追踪")
_CTRL = re.compile("|".join(_CTRL_WORD.split()))
_QUOTE = re.compile(r"「([^」]{1,24})」")
_OBJ_CTX = re.compile(r"(?:进入|打开|点击|查看|返回|选择|勾选|上传|列出|显示)[^「。；\n]{0,8}"
                      r"「([^」]{1,16})」")
_OBJ_VERB = re.compile(r"进入|打开|点击|查看|返回|选择|勾选|上传|列出|显示")
_LEAD_QUOTE = re.compile(r"\s*「([^」]{1,16})」")
_OF_VALUE = re.compile(r"([^，。；、\s「」]{1,16})的(?:取值|值|状态|条数|记录)")
_CJK = re.compile(r"[\u4e00-\u9fff]")
_SPLIT = re.compile(r"[，。、；,.;！!？?\s]+")
# 能区分场景的判定：只有**带具体对象的状态词**（绑定/授权关系类）才说明两条用例
# 测的是同一个对象。实测教训（2026-12-09 全量稿）：把「被拦截 / 生效 / 拒绝」算进
# 强判定后，一条链路用例会同时"撞上"上百条互不相干的页面级用例（拦截类、开关类
# 人人都命中），标注全是噪音。这类弱判定只参与键、不参与"同场景"判定。
_STRONG = frozenset({"绑定成功", "已绑定", "未绑定", "待授权", "未授权"})
_WEAK = frozenset({"关闭", "保持打开", "置灰", "不可编辑", "跳转", "被拦截", "拒绝",
                   "生效", "失效", "已失效", "解除", "重置", "清空",
                   "条数为 0", "不显示", "不再显示"})


def _norm(text: str) -> str:
    return _SPLIT.sub("", str(text or ""))


def _action(title: str) -> str:
    """动作前 3 字。链路标题常是「动作：结果」带冒号，取冒号前的动作段；
    结果词剥掉后为空时退回冒号后段（如「绑定准入主流程：取得准入…」）。"""
    t = _PREFIX.sub("", str(title or "").strip())
    head = _norm(re.split(r"[：:]", t)[0]) or _norm(t)
    act = _norm(_RESULT.sub("", head))[:3]
    if not act:
        tail = re.split(r"[：:]", t)[1] if "：" in t or ":" in t else t
        act = _norm(_RESULT.sub("", _norm(tail)))[:3]
    return act


def _identifiers(case: dict) -> set[str]:
    """真实字段名：标题与预期里「X」紧跟控件词/标点/行尾的引用（控件的操作对象）。

    步骤里的引号多是**取值**（车牌、协议名），不采；页面级用例的同一字段名也写在
    标题/预期里（「列头含「某字段」」），两边口径一致才对齐得上。
    """
    found: set[str] = set()
    for col in ("用例标题", "预期结果"):
        text = str(case.get(col) or "")
        for m in _QUOTE.finditer(text):
            q = m.group(1).strip()
            if not re.search(r"[\u4e00-\u9fff]", q):
                continue
            after = text[m.end():m.end() + 10]
            if _CTRL.match(after.lstrip()) or re.match(r"^\s*(?:[，。、；]|$)", after):
                found.add(_norm(q))
    return {f for f in found if f}


def _verdicts(case: dict) -> frozenset[str]:
    blob = "\n".join(str(case.get(k) or "") for k in ("用例标题", "预期结果"))
    return frozenset(_VERDICT.findall(blob))


def scene_key(case: dict) -> tuple[str, frozenset[str], frozenset[str]]:
    """场景键 (动作前 3 字, 字段名集, 判定集)；缺动作给空串、缺字段给空集。

    键本身**总返回**：判重（`drop_chain_duplicates`）按「三者都有」决定删不删；
    标注（`review_duplicates`）另有对象线，缺字段的条目靠判定线照样能标。
    """
    act = _action(str(case.get("用例标题") or ""))
    return act, frozenset(_identifiers(case)), _verdicts(case)


def set_covered(page_cases: list[dict]) -> None:
    """登记「已有独立用例的场景」：判重删掉的号改号再判时，要按**全部**页面级
    用例重新判，否则一条链路用例可能被判成与页面级用例重复、又因编号顺序不同
    绕过第二轮判重。进程内单线程调用（生成任务串行收尾），不跨任务共享状态。"""
    global _COVERED
    _COVERED = list(page_cases or [])


_COVERED: list[dict] = []


def drop_chain_duplicates(page_cases: list[dict],
                           chain_cases: list[dict]) -> tuple[list[dict], list[dict]]:
    """页面级为准，删掉链路里同场景的条目。返回 (保留的链路用例, 被删列表)。

    被删条目 {"no","title","by"}，by = 命中的页面级用例标题。
    """
    index: dict[str, list[tuple[frozenset, frozenset, str]]] = {}
    probe = list(page_cases or []) + _COVERED
    for c in probe:
        act, ids, verds = scene_key(c)
        if act and ids:
            index.setdefault(act, []).append((ids, verds, str(c.get("用例标题") or "")))
    kept: list[dict] = []
    removed: list[dict] = []
    for c in chain_cases or []:
        act, ids, verds = scene_key(c)
        hit = None
        if act and ids:                     # 三者齐全才删：判不准就留
            for pids, pverds, title in index.get(act, []):
                if pids & ids and (pverds & verds):
                    hit = title
                    break
        if hit:
            removed.append({"no": str(c.get("用例编号") or ""),
                            "title": str(c.get("用例标题") or ""), "by": hit})
            continue
        kept.append(c)
    return kept, removed


def summary(removed: list[dict]) -> str:
    if not removed:
        return "无跨来源重复"
    return "、".join(f"{r['no']}≈「{r['by'][:14]}」" for r in removed[:5])


def _objects(case, base: frozenset[str] = frozenset()) -> set[str]:
    """第二条身份线：链路用例与页面级用例**共有**的字段/控件名。

    ③ 判定结果重合管「同一状态」，④ 对象重合管「同一对象、判定写法不同」。
    对象只取「进入/点击/查看… 「X」」或「X的取值」里的名词——步骤里被输入/选择
    的值是数据，不是对象；状态词到处都有，也不算对象。
    """
    found: set[str] = set(base)
    for col in ("用例标题", "测试步骤", "预期结果"):
        text = str(case.get(col) or "") if isinstance(case, dict) else ""
        for m in _OBJ_CTX.finditer(text):
            q = m.group(1).strip()
            if not _CJK.search(q) or q in _STRONG or len(q) < 2:
                continue
            found.add(_norm(q))
            # 并列写法「查看「A」「B」「C」」：动词只带第一个引号，后面紧跟的
            # 引号是同一批被查看对象的延续（实测步骤里大量这样写）。
            pos = m.end()
            for _ in range(2):
                nxt = _LEAD_QUOTE.match(text, pos)
                if not nxt:
                    break
                q2 = nxt.group(1).strip()
                if _CJK.search(q2) and q2 not in _STRONG and len(q2) >= 2:
                    found.add(_norm(q2))
                pos = nxt.end()
        for m in _OF_VALUE.finditer(text):
            found.add(_norm(m.group(1)))
        # 分句内只看**动词之后、下一个引号之前**出现的引号名——分句里只要有
        # 一个动词，整句引号全算对象，会把前面被输入的值也算进来（实测误标）。
        for seg in re.split(r"[，。；\n、]", text):
            cut = _OBJ_VERB.search(seg)
            if not cut:
                continue
            for qm in _QUOTE.finditer(seg):
                if qm.start() < cut.start():
                    continue
                q = qm.group(1).strip()
                if _CJK.search(q) and q not in _STRONG and len(q) >= 2:
                    found.add(_norm(q))
    return {f for f in found if f}


_SCENE_PUNCT = re.compile(r"[\s\u3000【】\[\]()（）:：，,。.、；;！!？?\"'“”‘’]")


def _scene_text(text: str) -> str:
    """标题/步骤归一：去掉【正向】类前缀与标点空白，转小写。"""
    t = _PREFIX.sub("", str(text or "")).strip().lower()
    return _SCENE_PUNCT.sub("", t)


def _bigrams(text: str) -> set[str]:
    t = _scene_text(text)
    return {t[i:i + 2] for i in range(len(t) - 1)}


def _jaccard(a: set[str], b: set[str]) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


def scene_sim(a: dict, b: dict) -> tuple[float, float]:
    """返回 (标题相似度, 步骤相似度)，字符二元组 Jaccard，通用不认业务词。"""
    return (_jaccard(_bigrams(a.get("用例标题", "")),
                     _bigrams(b.get("用例标题", ""))),
            _jaccard(_bigrams(a.get("测试步骤", "")),
                     _bigrams(b.get("测试步骤", ""))))


def _kind(case: dict) -> str:
    m = re.search(r"【([^】]{1,6})】", str(case.get("用例标题") or ""))
    return m.group(1) if m else ""


def semantic_dup(a: dict, b: dict) -> bool:
    """跨批判重：标题高度相似，或标题近似且步骤高度相似，或步骤逐字重复。

    标题前缀正/负极性不同时，只认「标题+步骤同时相似」，避免把步骤模板
    相同但结论相反的正反例（成功 vs 拒绝）误判成重复。
    """
    title, step = scene_sim(a, b)
    ka, kb = _kind(a), _kind(b)
    if ka and kb and ka != kb:
        return title >= 0.25 and step >= 0.75
    return (title >= 0.5 or (title >= 0.25 and step >= 0.75) or step >= 0.9)


def objects_of(case: dict) -> frozenset[str]:
    """步骤里出现的操作对象集合（场景指纹用）。空集表示取不到对象。"""
    return frozenset(_objects(case))


def review_duplicates(page_cases: list[dict],
                      chain_cases: list[dict]) -> tuple[list[dict], list[dict]]:
    """判定结果或操作对象与页面级用例重合的链路条目，在**链路用例的备注**里标一句，不删。

    为什么只标不删：实测链路用例的交集里总有「有提示/关闭」这类任何场景都会
    出现的判定词，用交集删会误伤跨页回流、许可生效这类真正只有链路才测得到
    的场景。标注让人在评审时一眼看到"这条和页面级用例测同一件事"，删不删由
    评审有上下文地决定。被标注条目记在返回的第二项，供日志汇总。
    """
    def _count(text: str, w: str) -> int:
        return str(text or "").count(w)

    flagged: list[dict] = []
    for c in chain_cases or []:
        k = scene_key(c)
        objs = _objects(c)
        if not objs and not k[2]:
            continue                       # 对象、判定都取不到：不作判断
        blob = " ".join(str(c.get(x) or "") for x in ("用例标题", "测试步骤", "预期结果"))
        hit = None
        for p in page_cases or []:
            pk = scene_key(p)
            pblob = " ".join(str(p.get(x) or "") for x in ("用例标题", "测试步骤", "预期结果"))
            common = (k[2] & pk[2]) & _STRONG
            same_obj = objs & _objects(p)
            # 动作前缀相近（前两字）：链路用例的标题是"流程名：结果"，页面级是
            # "动作对象+判定"，前缀相近说明谈的是同一类操作
            near = bool(k[0][:2] and pk[0][:2] and k[0][:2] == pk[0][:2])
            emph = {s for s in common if _count(blob, s) >= 2 and _count(pblob, s) >= 2}
            # 多证据路：链路是后置分支（标题带「后/再」）且与页面级共用两个以上
            # 字段名——链路写的是同一对象后续发生的事，前置已被页面级单独覆盖。
            post = bool(re.search(r"后|再", str(c.get("用例标题") or "")))
            if len(common) >= 2 or emph or (same_obj and near) \
                    or (post and len(same_obj) >= 2):
                why = (f"判定重合（{'、'.join(sorted(common)[:3])}）" if common
                       else f"操作对象重合（{'、'.join(sorted(same_obj)[:3])}）")
                hit = (p, why)
                break
        if not hit:
            continue
        p, why = hit
        # 标注只写"这条和页面级用例测同一件事"，不写绑定的页面级条目标题：
        # 实测绑定哪一条完全取决于遍历顺序，常绑到一条不相干的用例上（会把
        # 评审往错的地方引）。哪条页面级用例重名，评审自己按备注对照即可。
        tag = f"与页面级用例可能重复（{why}），评审可择一保留"
        note = str(c.get("备注") or "").strip()
        if tag not in note:
            c["备注"] = (note + "；" + tag) if note else tag
        flagged.append({"no": str(c.get("用例编号") or ""),
                        "title": str(c.get("用例标题") or ""),
                        "by": str(p.get("用例标题") or "")})
    return chain_cases, flagged
