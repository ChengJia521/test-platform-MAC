"""8 维覆盖矩阵与优先级口径（用例生成侧的策略真源）。

维度由**内容确定性推断**，不采信模型自报：同一个批次里模型会把只点了
一次查询的用例也标成「S 安全」，门禁就形同虚设。模型给的「维度」字段
不参与统计，只在模型自报与推断不一致时提示一句。

口径（与两条生成链的提示词同源，勿单边改）：
    P0 关键写路径 → N/B/E + 需求里实有的维度取最典型 1~2 个
    P1 其他写操作 → N/B/E
    P2 读操作     → N/B

覆盖是**模块级**的（一个模块 = 一个 sheet = 一个功能点）：单条用例只承担
1~2 个维度，覆盖由同模块多条用例凑齐。要求每条都凑八维，只会把用例写成
「一条测十件事」的大杂烩，反而不可执行。

2026-11-17 改口径：「P0 八维全覆盖」已从两条 prompt 里撤掉（实测 -262 定版稿
46 个模块里 28 个被标缺维，缺的 37 个维度中 25 个是 S 安全——模型照新提示词写、
门禁按旧常量判，永远红）。真源跟着改，否则提示词与门禁各说一套。
"""

from __future__ import annotations

import re

# 维度全集，顺序即报告里的展示顺序。
DIM_ORDER = ("N", "B", "T", "E", "A", "D", "I", "S")

DIMENSIONS = {
    "N": ("正常", "标准合法输入走通主干，无报错"),
    "B": ("边界", "最大/最小/临界/空值/数量上限"),
    "T": ("类型", "字段格式、文件类型、字符类型、大小写"),
    "E": ("异常", "错误输入、服务报错、超时、中断"),
    "A": ("权限", "未登录、会话过期、角色无权限、越权"),
    "D": ("依赖", "第三方接口、上游服务、网络、回调丢失"),
    "I": ("幂等", "重复提交、连点、重复上传、覆盖结果"),
    "S": ("安全", "XSS/注入、超长串、特殊字符、敏感信息脱敏"),
}

# 各优先级要求覆盖的维度。**与 prompt_sections / case_prompt 的措辞同源**：
# 改这里必须同时改那两处，锁在 tests/test_case_prompt_unify.py。
# P0 不再是「八维全覆盖」——真交付稿凑不齐，硬要求只会让门禁永远红。
REQUIRED_BY_PRIORITY = {
    "P0": ("N", "B", "E"),
    "P1": ("N", "B", "E"),
    "P2": ("N", "B"),
}

# 标题前缀是最稳的信号：模型被要求三选一，且 spec 会拦非法前缀。
_PREFIX_DIM = (("【正向】", "N"), ("【边界】", "B"), ("【异常】", "E"))

_KEYWORDS = {
    # 边界不用「0 条」这类数字片段：它是「10 条」「100 条」的子串，会把正常用例
    # 误判成边界覆盖，边界主要靠【边界】前缀与「上限/临界/空值」判定。
    "B": ("最大", "最小", "上限", "下限", "临界", "空值", "空串", "为空", "空文件",
          "满额", "数量上限", "条数上限", "边界"),
    "T": ("格式", "类型", "后缀", "扩展名", "大小写", "日期格式", "小数点", "负数",
          "非数字", "字符集", "编码", "字段类型", "文件类型", "非法字符",
          # 字段校验矩阵（2026-10-31）：长度/数值/枚举类拦截都属「类型与格式」，
          # 生成规则新增了这几种用例，门禁不认就会把它们算成无效覆盖。
          "非负", "越界", "枚举", "长度上限", "超出长度", "特殊字符"),
    "E": ("报错", "失败", "异常", "超时", "中断", "不可用", "未返回", "错误提示",
          "降级", "崩溃", "无响应"),
    "A": ("权限", "未登录", "登录态", "会话", "越权", "token", "无权", "鉴权", "登录失败"),
    "D": ("依赖", "第三方", "上游", "下游", "接口异常", "服务异常", "网络断开",
          "断网", "推送", "外部系统", "回调"),
    "I": ("幂等", "重复提交", "重复点击", "连续点击", "连续两次", "连点",
          "多次提交", "二次提交", "重复上传", "重复", "覆盖", "刷新后", "重复执行",
          "只生成", "仅生成", "只新增", "仅新增"),
    "S": ("xss", "注入", "sql", "脚本", "敏感", "脱敏", "加密", "明文", "csrf",
          "超长字符串", "特殊字符", "参数篡改", "日志泄露"),
}
# 正常维度没有专属词表：前缀【正向】就够。这里只兜住无前缀的历史数据，
# 且刻意不收「成功」——异常用例的预期里常写「提示「提交成功」」，会被误算成正常。
_N_EXTRA = ("走通", "正常完成")
# 标题级正向信号词：模型漏写【正向】前缀时，标题里「成功/正确/正常/有效」
# 是可靠的 N 证据（异常用例标题写的是「失败/被拦截」，不会命中）。只看标题，
# 不看预期——预期里的「提示提交成功」属于异常断言，不能当 N 证据。
_N_TITLE_KW = ("成功", "正确", "正常", "有效")

# 读/写判定：写操作是「改变服务端状态」的动词，读操作是「看」。
_WRITE_KW = ("提交", "保存", "新增", "添加", "编辑", "修改", "删除", "导入", "上传",
             "批量", "启用", "停用", "发布", "生成", "创建", "更新", "配置", "绑定",
             "解绑", "下发")
# 标题点名的读操作：查询类用例的预期里常带「生成明细」「更新列表」等字样，
# 全文判定会把它误判成写操作、进而 P2 低于口径 P1（2026-10-30 实测 U2 四条）。
# 标题含读词且不含关键写路径词时，按标题定 read。
_READ_TITLE_KW = ("查询", "查看", "列表", "筛选", "搜索", "详情", "下载", "导出",
                  "展示", "显示", "预览")
# 关键写路径：走通它就是业务主链条，缺了等于没测。
# 「批量」不在此列：它只是限定词（批量检索/批量上图是读），真正的写会由
# 提交/导入/上传等动词命中；只写「批量」的用例按 P1 写操作或 P2 读处理。
_CORE_WRITE_KW = ("提交", "保存", "导入", "上传", "发布", "生成", "创建")
# 名词化的同一批词不是动作：「任务创建时间」「创建人」是列名/字段名。
# 只剥紧跟名词后缀的那一处，不改变别处的判定。
_WRITE_NOUN = re.compile(r"(?:提交|保存|导入|上传|发布|生成|创建)(?:时间|日期|人|者)")


def _text(case: dict) -> str:
    """判定用的全文：标题 + 步骤 + 预期 + 备注，统一小写便于匹配。"""
    parts = [case.get("用例标题", ""), case.get("测试步骤", ""),
             case.get("预期结果", ""), case.get("备注", "")]
    return "\n".join(str(p or "") for p in parts).lower()


def _action_text(case: dict) -> str:
    """这条用例**发起**的动作：标题 + 步骤。预期/备注是结果，不是动作。"""
    return "\n".join(str(case.get(k, "") or "")
                     for k in ("用例标题", "测试步骤")).lower()


def infer_dims(case: dict) -> list[str]:
    """按内容推断该用例覆盖的维度（可能有 1~3 个），按 DIM_ORDER 排序。"""
    title = str(case.get("用例标题", "") or "")
    # 场景级口径：只看本条发起/执行的标题+步骤，不把前置/备注/预期里的泛词当覆盖。
    text = _action_text(case)
    dims: set[str] = set()
    for prefix, dim in _PREFIX_DIM:
        if title.startswith(prefix):
            dims.add(dim)
    if any(w in text for w in _N_EXTRA) or any(w in title for w in _N_TITLE_KW):
        dims.add("N")
    for dim in DIM_ORDER:
        if dim == "N":
            continue
        if any(w in text for w in _KEYWORDS[dim]):
            dims.add(dim)
    # 「异常」维度标题里没有前缀但写了具体错误原因，也算异常覆盖。
    if not dims:
        dims.add("E" if any(w in text for w in _KEYWORDS["E"]) else "N")
    return [d for d in DIM_ORDER if d in dims]


def requirement_dims(requirement: str) -> tuple[str, ...]:
    """PRD 文本里出现了哪些维度的要求（复用 infer_dims 同一套关键词口径）。"""
    low = str(requirement or "").lower()
    if not low:
        return ("N",)
    dims = {"N"}
    for dim in DIM_ORDER:
        if dim == "N":
            continue
        kws = _KEYWORDS[dim] + (("安全",) if dim == "S" else ())
        if any(w in low for w in kws):
            dims.add(dim)
    return tuple(d for d in DIM_ORDER if d in dims)


def coverage_counts(cases: list[dict]) -> dict[str, int]:
    """本批用例覆盖的维度计数（按条计，含全部用例）。"""
    out: dict[str, int] = {}
    for case in cases or []:
        if isinstance(case, dict):
            for dim in infer_dims(case):
                out[dim] = out.get(dim, 0) + 1
    return out


def dim_name(code: str) -> str:
    """维度码 → 中文名（报告与提示统一用这个，避免两处措辞不一致）。"""
    return (DIMENSIONS.get(code) or (code, ""))[0]


def dim_labels(codes) -> str:
    """['N','E'] → 'N-正常/E-异常'，给提示语用。"""
    return "/".join(f"{c}-{dim_name(c)}" for c in codes)


def op_kind(case: dict) -> str:
    """读/写判定。标题点名读操作优先（见 _READ_TITLE_KW）；排除条件用标题级
    核心写词——is_core_write 是全文判定，「明细数据不生成」这类否定用法会
    误命中「生成」把查询用例挡回去。同时出现「上传」和「查看」时按写算
    ——写路径风险更高。"""
    title = str(case.get("用例标题", "") or "")
    if (any(w in title for w in _READ_TITLE_KW)
            and not any(w in title for w in _CORE_WRITE_KW)):
        return "read"
    text = _text(case)
    return "write" if any(w in text for w in _WRITE_KW) else "read"


def is_core_write(case: dict) -> bool:
    """关键写路径：提交/保存/导入/上传/发布/生成/创建 之一。

    「批量」是限定词不是动作，不计入——批量检索/批量上图属于读。
    只在**标题 + 步骤**里找：预期与备注里的「创建时间」「生成明细」是结果描述，
    不是这条用例发起的动作（2026-12-10 实测：正向用例里 32% 的关键词只出现在
    预期/备注，列表列头「创建时间」会把纯查询用例抬成 P0）。
    """
    text = _action_text(case)
    return any(w in _WRITE_NOUN.sub("", text) for w in _CORE_WRITE_KW)


def policy_priority(case: dict) -> str:
    """按口径该给的优先级（用于校验模型标的档，不用于覆盖判定）。

    只有「正向 + 关键写路径」才是 P0。关键模块里的异常/边界用例仍是 P1——
    否则一个模块里每条都要求 P0，优先级就失去了区分度。
    """
    if is_core_write(case) and str(case.get("用例标题", "")).startswith("【正向】"):
        return "P0"
    return "P1" if op_kind(case) == "write" else "P2"


def required_dims(priority: str) -> tuple[str, ...]:
    """该优先级要求覆盖的维度；未知档按 P1 处理（保守地多要，不少要）。"""
    return REQUIRED_BY_PRIORITY.get(str(priority or "").strip().upper(),
                                    REQUIRED_BY_PRIORITY["P1"])


def case_requirement(case: dict) -> tuple[str, ...]:
    """单条用例的维度要求：按**口径档**算，不按模型自报档。

    否则把关键写路径标成 P2 就能少要六个维度——那正是门禁要堵的漏洞。
    """
    return required_dims(policy_priority(case))


def priority_issues(case: dict) -> list[dict]:
    """优先级与操作类型不匹配。读操作标高是允许的（升级），写操作标低不行。"""
    stated = str(case.get("优先级", "") or "").strip().upper()
    if stated not in REQUIRED_BY_PRIORITY:
        return []                      # 非法档由 spec.P3 负责，这里不重复报
    floor = policy_priority(case)
    order = {"P0": 0, "P1": 1, "P2": 2}
    if order[stated] > order[floor]:
        return [{"code": "V2",
                 "detail": (f"优先级 {stated} 低于口径 {floor}"
                            f"（{'关键写路径' if floor == 'P0' else '写操作' if floor == 'P1' else '读操作'}）")}]
    return []


def module_requirement(cases: list[dict]) -> tuple[str, ...]:
    """模块要覆盖的维度 = 模块内最强档的要求（取并集，不会比单条更松）。"""
    required: list[str] = []
    for case in cases:
        for dim in case_requirement(case):
            if dim not in required:
                required.append(dim)
    return tuple(d for d in DIM_ORDER if d in required)


def matrix(module_cases: dict[str, list[dict]], strict: bool = False) -> dict:
    """模块级覆盖矩阵。

    参数是 {模块名: 用例列表}（与 spec.group_by_module 一致）。
    strict=True 时**任何**缺失的必需维度都算硬缺口；默认只把主干 N 与异常 E
    当硬缺口——八维全硬拦会让 Agent 永远收敛不了，其余维度以「待补」形式
    逐条列出，由 prompt 要求补齐。
    """
    hard_dims = set(DIM_ORDER) if strict else {"N", "E"}
    rows: list[dict] = []
    for name, cases in module_cases.items():
        covered: dict[str, int] = {}
        for case in cases:
            for dim in infer_dims(case):
                covered[dim] = covered.get(dim, 0) + 1
        required = module_requirement(cases)
        missing = [d for d in required if d not in covered]
        rows.append({
            "module": name,
            "total": len(cases),
            "required": list(required),
            "covered": covered,
            "missing": missing,
            "hard_missing": [d for d in missing if d in hard_dims],
            "ops": {k: sum(1 for c in cases if op_kind(c) == k)
                    for k in ("write", "read")},
        })
    return {
        "modules": rows,
        "required_all": [d for d in DIM_ORDER
                         if any(d in r["required"] for r in rows)],
        "missing_all": [d for d in DIM_ORDER
                        if any(d in r["missing"] for r in rows)],
        "hard_missing": [{"module": r["module"], "dims": r["hard_missing"]}
                         for r in rows if r["hard_missing"]],
        "weak_missing": [{"module": r["module"], "dims": r["missing"]}
                         for r in rows if r["missing"] and not r["hard_missing"]],
        "pass": not any(r["hard_missing"] for r in rows),
    }
