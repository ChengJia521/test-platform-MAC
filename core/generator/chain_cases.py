"""跨角色/跨页面全链路用例生成（项目无关，独立调用 + 质量闸门，2026-11-22）。

两类全链路，本模块都覆盖（共同本质：发起方操作 → 处理方处理 → 结果回流 → 发起方按结果再操作）：
  - 跨人类角色（某项目）：用户提交 → 运营审核 → 回流 → 用户再操作
  - 跨页面无审批角色（某项目数据查询类）：用户下载模板 → 上传 → 系统校验 →
    第三方查询 → 结果反馈页 → 用户下载异常列表/查看结果/上图
不写死角色/业务词/章节号：来源章节按通用 UI 交互强度排序，输出端四道闸门兜质量。

为什么不塞进分块生成（血泪教训，别重蹈）：之前把链路骨架注进每批指令，
三轮全是 1~2 条随机波动——分块时每批都认为"只写本单元"，链路骨架成了
没有哪一批负责写的无主文本（模型自述"全部归入单 sheet"）。所以跨角色
端到端链路必须**独立调用、独立 sheet**，不参与分块/配额裁剪。

模型不可用时（无链路信号、无密钥）逐字返回空，不硬编用例、不抛给主链路。
"""

from __future__ import annotations

import re

from core.generator import chain_matrix as cm

# ponytail: 体量旋钮，按模型网关单请求窗口调；原文取太多会撞 ~190s 504
_MAX_CHAPTERS = 7
_CHUNK_CHARS = 2500

_SYSTEM = """你是资深测试设计专家。基于给定的需求片段编写端到端跨角色/跨页面测试用例。
要求：
1. 步骤跨越多个页面或角色，串成完整链路：发起方操作→处理方处理→结果回流→发起方按结果再操作。
2. 每个业务分支（通过/驳回/撤销/补充/生效等）各写一条。
3. 步骤用文字描述真实页面操作，写明以谁操作；不要写纯技术实现链路（前端/服务/接口/第三方内部调用），
   也不要接口级动作（调用接口/服务端返回）。
4. 预期结果必须可判定（写明具体状态/提示/数据变化），禁止"按规则处理/以实测为准"这类空话。
   预期只能写**执行人在页面上看得见的变化**：列表某列显示什么值、页面提示什么、条数变
   成多少、跳到哪里。禁止写后台实现——例如"服务端校验后建立绑定""系统自动刷新"
   "数据写入数据库"，这些执行人看不到、无法判定；改写成它导致的页面结果（某行某列
   显示某值 / 某按钮置灰 / 列表新增 N 行）。写不出页面结果的，这条就不写。
5. 写「串得起来」的链路：多种业务主体接力（发起方→处理方→结果回流→发起方再操作），
   或**单一角色但跨 ≥2 个页面**的主流程（如进入门户→绑定资源→申请授权→查看结果）。
   只有单一角色且全程不跨页面的增删改查（同一列表页翻页/导出）不要写在这里。
   每条用"涉及角色"字段列出参与操作的不同业务主体（系统/第三方只是工具、不算主体），
   单一主体跨页面链路照写，角色字段只填实际出现的那个主体。
   涉及角色必须与测试步骤里实际出现的主体一致：步骤里只有发起方自己在操作、
   没有处理方介入的，就如实只标发起方（这类会被正确丢弃），
   绝不要为了让链路看起来跨主体而编造步骤里根本没出现的审核/运营角色。
只输出 JSON 数组，每个元素键为：用例标题、前置条件、测试步骤、预期结果、备注（备注标注来源章节号）、涉及角色（顿号分隔的业务主体名称，至少两个不同主体；系统/第三方工具不算）。不要输出其他文字。"""

# 三组流转信号 = 软件需求通用语言（非项目业务词），用于判用例链路完整性
_FLOW_START = ("下载", "上传", "录入", "提交", "新增", "选择", "查询", "触发", "填写", "导入", "发起")
_FLOW_PROC = ("校验", "审核", "处理", "回源", "分析", "优化", "落库", "轮询", "解析", "编排", "检索")
_FLOW_BACK = ("返回", "反馈", "结果", "页面", "列表", "提示", "展示", "查看", "重新上传", "重新提交")
_PAGE_WORD = re.compile(r"页面|列表|提示|展示|反馈|结果")
# 页面名词：判「跨页面」时只认这些实体词，不认「显示/展示」这类观察动词
_PAGE_NOUN = re.compile(r"页面|列表|弹窗|详情|表单|入口")
# 步骤编号：跨项目通用的结构信号。真链路 3~6 步，单步伪链路 1 步——
# 比枚举动作词可靠（领域词/按钮词都枚举不完，见历史 12 类业务误杀）。
_STEP_NUM = re.compile(r"(?:^|[；;。\n])\s*\d+[.、)]")

# 空话预期：只说"按规则处理/展示"而无具体可判定结果
_EMPTY_EXPECT = re.compile(
    r"按.{0,6}(规则|配置|默认|实际|情况).{0,4}(处理|展示|记录|执行|操作|更新)"
    r"|以实测为准|按实际情况|视实际情况|具体以.{0,8}为准"
)
# 接口级步骤：技术实现动作，不是页面操作
_API_STEP = re.compile(
    r"调用接口|接口返回|通过接口|经接口|服务端(处理|返回|调用|校验)"
    r"|后端(返回|处理)|数据库(查询|写入|返回)|请求参数|响应参数"
    r"|HTTP|API|json报文|调用服务", re.I
)
_BRACKET = re.compile(r"【([^】]{1,12})】")

# 后台实现语言：描述的是「系统内部怎么做」，执行人在页面上核不到（2026-12-09 实测：
# 链路用例预期写成「服务端校验所有人一致后直接建立绑定」「关系状态更新为已绑定」，
# 与页面级用例的「该车「绑定状态」显示「已绑定」」讲同一件事，却判不了 PASS/FAIL）。
# 判据是句式不是业务词：出现这些词且**同句没有**页面可观测量（「」取值/数字/显示/
# 转为/置灰…）时，这一句判为后台语言。
_BACKEND = re.compile(
    r"服务端|后端|数据库|数据写入|写入数据库|接口|缓存|队列|回调|落库|报文|请求|响应"
    r"|同步至|推送至|持久化|校验通过后|处理后|系统自动")
_OBSERVABLE = re.compile(r"「[^」]+」|\d|显示|展示|变为|转为|置灰|不可|提示|跳转|不显示|出现")


def _backend_lines(exp: str) -> list[str]:
    """预期里既像后台实现、又给不出页面观测量的句子。

    判定口径（2026-12-09 第二版）：按**分号/换行**切句——后台语言常与页面结果
    混在同一个分句里（「提交成功，服务端校验所有人一致后直接建立绑定」），按句号
    切会把「提交成功」的观测量借给后台句，永远判不出来。切完再抹掉编号。
    """
    bad = []
    for line in re.split(r"[；;\n]", str(exp or "")):
        s = re.sub(r"^\s*\d+[.、)]\s*", "", line).strip()
        if s and _BACKEND.search(s) and not _OBSERVABLE.search(_BACKEND.sub("", s)):
            bad.append(s)
    return bad

# PRD 通用结构标记（非业务词）：命中说明该章在描述端到端流程/状态/接力。
# 领域 PRD（购物/支付/请假）的角色词不在 chain_matrix 词表里，靠结构信号兜底选章节。
_STRUCT_HINT = ("主流程", "状态机", "权限矩阵", "前置条件", "分支", "操作者", "角色", "触发方式", "流程")


def _ui_buttons(text: str) -> int:
    """正文里的真实 UI 按钮/入口【...】数，排除"表1/表2"这类表格标记。
    跨项目通用的原文质量信号：业务功能章节多，纯技术/非功能章节几乎没有。"""
    return sum(1 for b in _BRACKET.findall(text or "") if not re.fullmatch(r"表\d+", b))


def _pick_sources(chapters: dict, fragments: list[dict], max_chapters: int) -> list[str]:
    """role 类来源前置，其余按 UI 交互强度排序——不认项目/章节号/角色词。
    某项目业务章（按钮 16/35）自动排前，纯技术章（≤2）沉底被截断。

    领域兜底：chain_matrix 的角色/组件词表只认通用词，购物(买家/商家)、
    支付(持卡人/商户)、请假(员工/HR)等 PRD 抽不出片段——此时按 PRD 通用
    结构信号（标题含主流程/状态机/前置条件 + UI 按钮密度）直接选章节原文，
    让模型自己从正文理解角色接力，不依赖任何写死的角色词。"""
    nums: list[str] = []
    role_nums: set[str] = set()
    for f in fragments:
        if f["kind"] == "role":
            role_nums.update(f["sources"][:4])
        for n in f["sources"][:6]:
            if n in chapters and n not in nums:
                nums.append(n)

    def struct_score(n: str) -> int:
        ch = chapters.get(n) or {}
        head = str(ch.get("title") or "") + str(ch.get("path") or "")
        return 1 if any(mk in head for mk in _STRUCT_HINT) else 0

    def score(n: str) -> tuple:
        # role 链来源真正前置（覆盖模块面广）；其余按结构标记 + UI 按钮密度。
        # 注意不能用 `any(n in f["sources"] ...)`：nums 全来自 fragment 来源，
        # 该条件对所有候选恒真，会让 role 优先失效、只剩按钮密度把 role 章挤掉。
        return (
            1 if n in role_nums else 0,
            struct_score(n),
            _ui_buttons(str((chapters.get(n) or {}).get("text") or "")),
        )

    if fragments:
        candidates = nums
    else:
        candidates = list(chapters)
        # 无结构信号且无按钮的章节（术语表/附录）直接跳过，不喂模型
        candidates = [
            n for n in candidates
            if struct_score(n) or _ui_buttons(str((chapters.get(n) or {}).get("text") or "")) >= 2
        ]
    candidates.sort(key=score, reverse=True)
    return candidates[:max_chapters]


def _chain_block(fragments: list[dict], covered: list[str] | None = None) -> str:
    lines = [
        "【跨模块链路片段（来源章节号可追溯）】",
        "下列片段摘自需求文档，描述页面/角色间接力关系。请把它们串成端到端链路用例：",
        "发起方操作 → 处理方处理 → 结果回流 → 发起方按结果再操作；",
        "每个环节展开通过/驳回/生效/过期/撤销等分支，备注标注来源章节号。",
        "注意：只写用户在页面上可操作、有结果反馈的业务链路；纯技术实现链路不要写。",
    ]
    for f in fragments[:12]:
        lines.append("- %s：%s（来源 %s）" % (
            f["module"], " → ".join(f["chain"]), ",".join(f["sources"][:4])
        ))
    if covered:
        # 已单独成文的页面级用例：链路用例要写的是「把页面串起来之后才出现的结果」
        # （跨页回流、许可生效后的自动状态、多步之后的幂等），不是把其中某一页的
        # 单步场景再叙述一遍。只给标题、不给正文——不让模型照着页面级用例抄。
        lines.append("【已单独成文的页面级用例：下列场景已有独立用例，链路用例请写它们"
                     "串起来之后的新结果，不要重复其中单步场景】")
        lines.extend(f"- {t}" for t in covered[:80])
    return "\n".join(lines)


def _dedup_key(title: str) -> str:
    """用例标题归一：去【前缀】与括号补充，去空白——同一场景不同措辞算重复。"""
    t = re.sub(r"^【[^】]*】", "", str(title or "").strip())
    t = re.sub(r"[（(][^）)]*[）)]", "", t)
    return re.sub(r"\s+", "", t)


_ROLE_SPLIT = re.compile(r"[、,，;；/|]")


def _roles(c: dict) -> set[str]:
    """模型标注的涉及角色去重。支持字符串（顿号/逗号分隔）或数组，不认具体角色词。"""
    raw = c.get("涉及角色") or ""
    parts = [str(x) for x in raw] if isinstance(raw, (list, tuple)) else _ROLE_SPLIT.split(str(raw))
    return {p.strip() for p in parts if p.strip()}


def quality_filter(cases: list[dict]) -> tuple[list[dict], dict]:
    """五道闸门，返回 (合格用例, 各类丢弃计数)。纯函数，可单测。

    第 5 道「单主体」：独立 sheet 只放整体业务跨主体链路；同一角色连续操作
    （如单用户查询/导出/翻页）属模块主流程，应留在各自模块 sheet，这里丢掉。
    判据是模型标注的涉及角色去重 ≥2 —— 不写死角色词表（枚举不完，领域 PRD 抽不出）。
    """
    kept: list[dict] = []
    dropped = {"空话预期": 0, "接口级步骤": 0, "链路不完整": 0, "单主体": 0, "重复": 0,
               "后台语言预期": 0}
    seen: set[str] = set()
    for c in cases:
        exp = str(c.get("预期结果") or "")
        steps = str(c.get("测试步骤") or "")
        if not exp.strip() or _EMPTY_EXPECT.search(exp):
            dropped["空话预期"] += 1
            continue
        # 预期写的是系统内部怎么实现、给不出页面上看什么：执行人判不了 PASS/FAIL，
        # 这种条目比缺一条更糟（评审会当成已验证过的断言）。整条不入表。
        if _backend_lines(exp):
            dropped["后台语言预期"] += 1
            continue
        if _API_STEP.search(steps):
            dropped["接口级步骤"] += 1
            continue
        blob = steps + " " + exp + " " + str(c.get("用例标题") or "")
        stages = sum(1 for grp in (_FLOW_START, _FLOW_PROC, _FLOW_BACK) if any(w in blob for w in grp))
        # 链路完整判定不枚举动作词（领域词不可枚举）：命中任一结构信号即算链路——
        # 三段流转词全命中 / 跨页面节点≥2 / 步骤编号≥3。单步伪链路三者皆无才丢。
        nodes = _ui_buttons(blob)
        steps_n = len(_STEP_NUM.findall(steps))
        # 链路完整（任一即算）：三段流转词全命中 / 跨页面节点≥2 / 编号步骤≥3
        # 且正文出现≥2 个不同页面名词。单步伪链路三者皆无才丢。
        classic = (stages >= 3 or nodes >= 2 or steps_n >= 3) and bool(_PAGE_WORD.search(blob))
        cross_page = (nodes >= 2
                      or (steps_n >= 3 and len(set(_PAGE_NOUN.findall(blob))) >= 2))
        if not (classic or cross_page):
            dropped["链路不完整"] += 1
            continue
        # 单角色不一定是伪链路：单角色跨多个页面的主流程（进入门户→绑定资源→申请授权）
        # 正是维护者要的「串起来」。只有角色单一且没跨页面才算模块内增删改查。
        if len(_roles(c)) < 2 and not cross_page:
            dropped["单主体"] += 1
            continue
        key = _dedup_key(c.get("用例标题") or "")
        if key in seen:
            dropped["重复"] += 1
            continue
        seen.add(key)
        kept.append(c)
    return kept, dropped


def _normalize(d: dict) -> dict | None:
    """模型 JSON 一条 → 标准用例 dict；标题空则弃。"""
    title = str(d.get("用例标题") or d.get("title") or "").strip()
    if not title:
        return None
    steps = d.get("测试步骤") or d.get("steps") or ""
    if isinstance(steps, list):
        steps = "\n".join(f"{i + 1}. {str(s).strip()}" for i, s in enumerate(steps))
    return {
        "用例标题": title,
        "来源流程": str(d.get("来源流程") or "").strip(),
        "前置条件": str(d.get("前置条件") or "").strip(),
        "测试步骤": str(steps).strip(),
        "预期结果": str(d.get("预期结果") or "").strip(),
        "备注": str(d.get("备注") or "").strip(),
        "涉及角色": d.get("涉及角色") or "",  # 闸门判跨主体用；不写进交付 sheet
        "模块": "跨角色全链路",
        "优先级": str(d.get("优先级") or "P1").strip(),
    }


def _journey_block(chapters: dict) -> tuple[str, list[str]]:
    """PRD 里有显式旅程时，把旅程/分支清单当作业表下发（按旅程逐条交）。"""
    try:
        from core.generator import flow_extract
        flows = [f for f in flow_extract.extract(chapters).get("flows") or []
                 if f.get("source") == "explicit" and f.get("steps")]
    except Exception:                      # noqa: BLE001  切不出旅程就退回原提示
        return "", []
    if not flows:
        return "", []
    import re as _re
    lines = ["【本次 PRD 写明的旅程清单（按旅程逐条交作业，不许自由发挥）】"]
    flows = [dict(f, name=_re.sub(r"^\s*旅程\s*\d+[A-Za-z]?\s*[：:]\s*", "", f["name"]))
             for f in flows]
    for f in flows[:12]:
        lines.append("- 旅程「%s」：%s" % (f["name"], " → ".join(f["steps"])))
        for br in (f.get("branches") or [])[:8]:
            lines.append("    分支：%s" % br)
    lines.append("要求：每个旅程至少一条用例，旅程下的每个分支各写一条；"
                 "备注开头写「来源流程：%s」这样的旅程标题原文。" % flows[0]["name"])
    return "\n".join(lines), [f["name"] for f in flows[:12]]


def generate(chapters: dict, project: str, invoke=None,
             max_chapters: int = _MAX_CHAPTERS,
             chunk_chars: int = _CHUNK_CHARS,
             covered: list[str] | None = None) -> tuple[list[dict], dict]:
    """链路片段 + 原文 → 独立调模型 → 闸门过滤。

    invoke 可注入（签名 ``(messages) -> reply``，reply 有 ``.content``），
    便于单测不烧 token。返 (用例, 统计)；无链路信号时返回空，不硬编。
    covered：本次交付稿里已有用例的标题，下发给模型让它避开重复的单步场景。
    """
    data = cm.extract(chapters)
    fragments = data["fragments"]
    stats = {"modules": data["module_count"], "fragments": len(fragments)}

    nums = _pick_sources(chapters, fragments, max_chapters)
    if not nums:
        stats["reason"] = "no_chain"
        return [], stats

    chunks = []
    for n in nums:
        ch = chapters.get(n) or {}
        txt = str(ch.get("text") or "")[:chunk_chars]
        chunks.append("【章节 %s %s】\n%s" % (n, ch.get("title", ""), txt))
    material = "\n\n".join(chunks)
    stats["source_chapters"] = len(nums)

    from langchain_core.messages import HumanMessage, SystemMessage
    journey_text, journey_names = _journey_block(chapters)
    stats["journeys"] = journey_names
    human = (
        ((journey_text + "\n\n") if journey_text else "")
        + _chain_block(fragments, covered)
        + "\n\n====== 章节原文 ======\n" + material
        + "\n\n请为上述链路编写端到端跨角色/跨页面用例，每条严格按"
          "「发起方操作 → 处理方 → 结果回流 → 发起方再操作」串联，覆盖每个分支。"
    )
    if invoke is None:
        from core.agents.case_agent.llm import get_llm
        # 全链路用例要能稳定复现：局部锁 temperature=0 压住采样随机性。
        # 用 model_copy 出副本改，绝不改全局 models.json（那会影响主用例生成链路）。
        invoke = get_llm().model_copy(update={"temperature": 0}).invoke
    reply = invoke([SystemMessage(content=_SYSTEM), HumanMessage(content=human)])
    raw = reply.content if hasattr(reply, "content") else str(reply)

    from core.agents.case_agent.graph_util import parse_json_array
    parsed = parse_json_array(raw)
    cases = [c for c in (_normalize(d) for d in parsed) if c]
    stats["raw"] = len(cases)
    kept, dropped = quality_filter(cases)
    stats["dropped"] = dropped
    stats["kept"] = len(kept)
    return kept, stats
