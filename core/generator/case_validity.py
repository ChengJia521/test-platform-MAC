# -*- coding: utf-8 -*-
"""用例成立性判据（2026-11-04）：一条用例是不是真的能被执行、能判 PASS/FAIL。

## 为什么需要这一层

平台原有的 8 维交付审计查的是「句子写得好不好」：控件有没有出处、预期有没有
可判定实体、步骤与预期是否对齐。实测一批 97 条的产物里，46 条是
「步骤：定位到 X，逐项核对呈现内容与需求原文是否一致；预期：X 页面上应看到
<需求说明栏原文>」——**所有维度全部通过**：出处就是需求原文（自证）、实体就是
照抄的枚举与数字、条数也对齐了。人工一眼就知道那不是用例。

本模块补的是**用例层**判据，回答测试工程师的四个问题：

1. 实现错了这条会 FAIL 吗（预期唯一、有可观测落点）；
2. 预期能不能判（不许「或 / 若 / 待确认 / 见澄清清单」）；
3. 换个人照着能执行吗（每步有动作、前置写清数据怎么来）；
4. 和别的用例重复覆盖吗（页面 + 控件 + 输入类别三元组）。

判据全部是**语言模式**，不含任何业务名词——这是项目的通用性红线：换一个
完全不相干的需求文档，同一套判据照样成立。

## 与 8 维审计的分工

8 维审计给分档（可交付 / 有条件 / 打回），本模块给布尔结论（成立 / 不成立）。
两者不可互相替代：一句写得漂亮的需求复述，8 维可能满分，但这里判不成立。
"""
from __future__ import annotations

import re
from collections import defaultdict
from difflib import SequenceMatcher

__all__ = ["judge", "judge_batch", "RULES", "_DANGLE", "_strip_tail", "missing_elems"]

# ---------------------------------------------------------------- 语言模式词表
# 动作：一句步骤至少要有一个能落到界面上的动词。「等待 X 变为 Y」不是动作，
# 是条件——要写「点击什么、观察哪里」（V3.2 test_point_validation §1）。
_ACT = re.compile(
    r"点击|输入|选择|上传|下载|查看|读取|切换|打开|勾选|发起|修改|保持|记录|"
    r"准备|开启|尝试|拖动|观察|使用|进入|切回|分别|依次|将|填|全选|停留|退出|"
    r"重新|核对|确认|删除|计算|访问|登录|播放|暂停|勾选|双击|滚动|刷新|提交|"
    r"设置|定位到|定位|保存|前往|返回|另存|导出|导入|勾选|拖动|缩放|悬浮|数到|清空|等待|"
    r"选中|关闭|放大|缩小|录入|调整|展开|收起|重置|排序|绑定|复制|粘贴|"
    r"按[^，。；]{0,8}键|查询|搜索|筛选|解析|新增|加载|悬停|绘制|下钻|框选"
)
# 落点：预期里能被眼睛核到的东西。只有「正常 / 成功」而没有对象，等于没说。
_LAND = re.compile(
    r"\d|「[^」]{1,40}」|【[^】]{1,20}】|"
    r"置灰|拦截|回显|禁用|无刷新|不出现|不显示|不自动|被拒绝|被清空|"
    r"可点击|不可点击|一致|可见|完整|正确|失败|成功|为空|空态|保持不变|无报错|无提示|"
    r"选中|标红|高亮|置灰|跳转|重定向|弹出|关闭|消失|刷新|显示|展示|呈现|进入|加载|通过|渲染|"
    r"返回|调用|打开|开启|发起|执行|触发|落库|写入|更新|跳转至|"
    r"受理|校验|抛出|出现|含|格式|生成|加快|加速|停住|排列|降序|升序|"
    r"保留|填入|填充|置为|清空|回填|"
    r"置顶|置底|排序|最上|最下|"
    # 「图标沿线段移动」「指针停在原地」也是眼睛能核的行为（动没动、停没停）；
    # 「页面出现提示」本身可判（有/无提示）；「重定向到登录页」与跳转同级。
    r"提示|移动|停在|静止|复位|"
    r"≥|≤|=|条|行|项|次"
)
# 预期不唯一 / 口径未定却硬写断言：一律判不成立，应挪到待澄清清单。
_UNDECIDABLE = re.compile(
    r"或第二次|或被|或给出|或返回|"
    r"若实际|若实现|若采用|两种实现|均合理|口径待|判定口径见|需产品确认|"
    r"见\s*Q\d|见澄清清单|以产品确认|待定|待澄清|"
    r"正常显示|合理展示|一切正常|功能正常|显示正常|适当|流畅|可能|大概"
)
# 不可观测的内部状态：页面上根本看不到，执行人无从判。
_INTERNAL = re.compile(r"无内部溢出|无异常堆栈|内部截断|不卡死|无幽灵数据|内存无泄漏|线程安全")
# 悬空断言（V10）：预期句以「变更/结果动词 + 为/至」收尾却无目标态/宾语，
# 执行人无法判 PASS/FAIL（如「记录状态变为」「类型变更为」后面什么都没写）。
# 纯语言模式、零业务词：列举必须带补语的动词，句尾命中即悬空。
# 裸「为」用负向环视排除 行为/人为/作为/以为/认为 这类合法收尾词，避免误报；
# 裸「至」安全（中文无常见名词以「至」单字收尾）。
_DANGLE = re.compile(
    r"(?:"
    r"变为|成为|更新为|设置为|变更为|修改为|调整为|标记为|置为|转为|改为|"
    r"升级为|降级为|切换为|转换为|解析为|编码为|替换为|拆分为|合并为|拆成|合并成|"
    r"跳转至|跳至|前往至|重定向至|滚动至|移动至|拖至|拉至|定位至|滑动至|"
    r"(?<!行|作|以|认|人)为|至"
    r")$"
)


# 自相矛盾（V12）：同一份预期里「列表有既有记录」与「列表 0 条」并存。
# 两条都是纯语言模式：不带项目名、不带业务词，换项目同样成立。
_LIST_HAS = re.compile(
    r"(?:列表|结果区|表格)[^。，；\n]{0,10}(?:展示|显示)[^。，；\n]{0,6}(?:已绑定|已存在|该条|已有)")
_LIST_ZERO = re.compile(
    r"(?:列表|结果区|表格)[^。，；\n]{0,10}(?:显示|展示)[^。，；\n]{0,4}(?<!\d)(?:0|零)\s*[条行个]")
# 移除类动作会让「先有后无」合法，出现即不判。
_REMOVE_ACT = re.compile(r"删除|解绑|解除|移除|清除|重置|作废|失效|停用")


# V13 绝对计数臆造（2026-12-14）：前置声明了环境数据条数（存在 3 条/共 5 条），
# 预期却写死另一个绝对条数（全部 1061 条/合计 99 条）——条数来自环境数据，不是需求承诺。
_COUNT_PRE = re.compile(r"(?:\d{1,6})\s*(?:条|行|个|项)")
_ABS_COUNT = re.compile(
    r"(?:全部|共|总共|合计|总计|包含全部|显示全部|共计)\s*(\d{1,6})\s*(?:条|行|个|项)")

# V14 权限盲区（2026-12-14）：前置是「无 X 权限的账号 / 未授权 / 没有某角色」，
# 预期却断言页面正常打开、操作可执行，且没有任何拒绝/隐藏/提示字样。
_DENIED_ACCOUNT = re.compile(
    r"(?:无|没有|缺少)[^，。；\n]{0,12}权限|未(?:获|被)?授权|无权限|非授权|"
    r"(?:无|没有)[^，。；\n]{0,8}角色")
_ALLOW_EXPECT = re.compile(
    r"正常打开|正常显示|正常展示|可执行|可操作|可点击|能进入|进入成功|打开成功|"
    r"操作成功|正常进入|展示正常|可见")
_DENY_EXPECT = re.compile(
    r"无权|权限不足|拦截|拒绝|禁止|不可|不能|不显示|隐藏|不展示|提示|403|无法|失败|"
    r"置灰|不可用|无权限")


# 硬要素：缺了这条用例就没法执行或结论不可信。环境与版本不在其中（2026-12-11）：
# PRD 里没有 base_url，人工执行也不依赖它写在用例里，它是 UI 自动化的增强项。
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
# 「条件当操作」：句子以条件开头，没说要做哪个动作。
# 注意：等待任务处理完成 / 等待回放结束 是异步测试里真实要做的步骤（等一个事件结束），
# 不算「条件当操作」，所以 等待 不在这里；它已在 _ACT 里认作动作。
_COND_AS_STEP = re.compile(r"^(?:口径待|若|按「|当.{0,8}时|假设)")
# 前置条件最少实质字数（去编号/标点/空白后）。语言结构阈值，不是项目事实：
# 短于这个长度写不成一句可复现的前置。全库 25081 条实测：命中 24 条，全部是空串。
_MIN_PRE = 6
_PUNCT = re.compile(r"[\s\W_]+")
# 编号前缀；一张表里的步骤 / 预期行。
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
    # 同一句话在不同模块上各测一遍不是重复覆盖（不同页面对象）：与 F 维、T2 同口径按模块判。
    # 2026-12-02 实测 3 组误报全是跨模块的同名幂等用例。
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
    "V15": "角色权限与需求权限矩阵冲突（矩阵禁用的角色执行该操作且预期放行）",
    "V16": "控件类型不匹配（对按钮/枚举/虚构控件执行输入操作）",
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
        # 「等待 X 后再次发起操作」是条件+动作；只有整句没有任何动作时，
        # 条件句才算「以条件当操作」（真正的缺 HOW）。
        if _COND_AS_STEP.search(s) and not _ACT.search(_COND_AS_STEP.sub("", s)):
            bad.append("V6")
    for e in expects:
        if not _LAND.search(e):
            bad.append("V3")
        # V10 悬空断言：变更动词收尾却无目标态（如「记录状态变为」）。与 quality_check
        # 的 E5 共用同一把 _DANGLE 尺子，事后判定器与生成自检口径一致。
        if _DANGLE.search(_strip_tail(e)):
            bad.append("V10")
        # 引号里是产品原文（「…可能需要一段时间。」），不是我们的口径不确定：
        # 判 V4 前先剥引号，否则照抄的确认文案反而被判「待确认」（实测 4 条假阳性）。
        if _UNDECIDABLE.search(re.sub(r"「[^」]{1,60}」", "", e)):
            bad.append("V4")
        if _INTERNAL.search(e):
            bad.append("V5")
        # 「按「X」过滤后列表只剩 1 行」是条件+结果，不是缺 HOW 的操作步骤；
        # 只有「按…」后面没有结果落地时才算 V6（2026-12-02 实测 1 条误报）。
        if _COND_AS_STEP.search(e) and "后" not in e:
            bad.append("V6")
    # V12：同一份预期里既说「列表展示已绑定/该条/已有记录」，又说「列表 0 条」，
    # 且步骤里没有移除类动作。2026-12-10 判例 UI-020（前置已有绑定记录，预期 0 条）。
    # 全库标定：25081 条 0 误报（POS 与 ZERO 从未在同一条里同时出现）。
    _exp = "\n".join(expects)
    if (_LIST_HAS.search(_exp) and _LIST_ZERO.search(_exp)
            and not _REMOVE_ACT.search(str(case.get("测试步骤") or ""))):
        bad.append("V12")
    # V13 绝对计数：前置里有环境条数时，预期出现「全部/合计 N 条」且该 N 不在前置条数里。
    pre = str(case.get("前置条件") or "")
    pre_nums = {int(x) for x in re.findall(r"(\d{1,6})\s*(?:条|行|个|项)", pre)}
    for e in expects:
        for n in _ABS_COUNT.findall(e):
            if pre_nums and int(n) not in pre_nums:
                bad.append("V13")
                break
    # V14 权限盲区：前置限定无权限/未授权账号，预期全是放行且无拒绝语义。
    if _DENIED_ACCOUNT.search(pre):
        expt = "\n".join(expects)
        if _ALLOW_EXPECT.search(expt) and not _DENY_EXPECT.search(expt):
            bad.append("V14")

    # V7 只判「有没有写」：关键词计数曾被当成四要素判据，结果是「权限权限权限」
    # 通过、「账号、环境」不通过（2026-12-11 复核）。要素覆盖是 W7 的事，逐项判。
    if len(_PUNCT.sub("", _NUM.sub("", pre))) < _MIN_PRE:
        bad.append("V7")

    # V9：预期整段照抄需求说明栏。三条豁免都是**合法形态**：
    # ① 需求明写的提示文案用「」按原文引用——先剥引号再比对；
    # ② 清单式断言（「区域可见：甲、乙、丙」）——短枚举项剥掉后只剩骨架；
    # ③ 日期/时间/数值——值本来就该从需求取，把值抄对不是抄本，比对前打码。
    # 实测标定（2026-11-04）：合法行为句（页面流转/带值断言）与需求的连续重合
    # ≤16 字；说明栏成段搬运 ≥25 字。阈值取 18，两侧都有余量。
    if requirement:
        req_n = _mask_values(re.sub(r"\s+", "", requirement))
        for e in expects:
            # 产品原文引用有两种写法：「」与 ""（生成侧混用）。两种都是照需求抄的**文案**，
            # 不是本用例自己写的判定句，一律先剥掉再比正文（2026-12-02 实测：只剥「」会
            # 把「停用后该部门及其下级部门一并停用」这类整段确认文案判成照抄）。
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
    return sorted(set(bad))


_CITED = re.compile(r"「[^」]{1,60}」|\"[^\"\n]{1,60}\"|“[^”\n]{1,60}”")
_ENUM_ITEM = re.compile(r"[、，,]\s*[^\s、，,。；：]{1,8}(?=[、，,。；]|$)")
# 日期时间与数值：YYYY-MM-DD HH:MM / HH:MM / 纯数字。这些是带出处的值。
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
