"""跨模块/跨角色链路骨架抽取（通用规则，2026-11-22）。

需求文档里"系统级全链路"信息散落在两类地方，光靠检索片段串不起来：

  A. 结构化字段（状态机 / 权限矩阵 / 前置条件 / 分支 / 操作者）：
     标题带这些字样的章节，正文用"运营审核通过""用户修改后重新提交"
     这类"角色+动作"词描述角色间接力。
  B. 正文共现（组件交互说明这类没写结构化字段的文档）：
     多个架构角色词（前端/后端/组件/接口/服务/数据库/第三方/鉴权）
     在同一章正文共现，暴露"谁调用谁、谁产出谁消费"的调用链。

本模块只读章节库 dict（number -> {title,path,text,...}），不认项目名、
不认业务对象、不认固定章节号。产出带章节号 provenance 的**紧凑链路片段**
（不是全文），供生成阶段注入，让用例覆盖跨角色端到端链路。

为什么不放 flow_matrix：那个模块只抽"主流程"表的单模块线性步骤；这里抽的是
跨模块/跨角色的耦合接力片段，两者互补。串成完整链路交给生成阶段的模型——
纯正则能给出可靠片段，但"谁批准谁、结果怎么回流"要语义理解。
"""

from __future__ import annotations

import re
from collections import defaultdict

# 架构角色词（跨项目通用，非业务对象）——用于正文共现信号（类型 B）
_ARCH_ROLES = (
    "前端", "后端", "组件", "接口", "服务", "数据库", "第三方", "鉴权",
    "网关", "服务端", "客户端", "中台",
)

# 业务角色词（跨项目通用）——用于角色+动作识别（类型 A）
_ACTORS = ("用户", "运营", "管理员", "系统", "平台")
_ACTION_TAIL = (
    r"(?:通过|驳回|审核|提交|确认|撤销|生效|失效|拒绝|回复|同步|更新|"
    r"关闭|开启|删除|新增|创建|绑定|解绑|申请|通知|取消|暂停|恢复)"
)
_ROLE_ACTION = re.compile(
    r"(用户|运营|管理员|系统|平台)([\u4e00-\u9fa5]{0,6}" + _ACTION_TAIL + r")"
)

# 结构化字段标题标记（跨项目通用的测试设计文档结构，非业务词）
_STRUCT_MARKERS = ("状态机", "权限矩阵", "前置条件", "分支", "操作者", "角色", "触发方式")

# 分支词（跨项目通用）——展开通过/驳回/撤销等链路分支
_BRANCH_WORDS = (
    "通过", "驳回", "拒绝", "撤销", "生效", "失效", "过期", "到期",
    "重新提交", "补充", "关闭", "解除", "解除绑定",
)

_FR_PREFIX = re.compile(r"^FR-[A-Z]+-\d+\s*")
# ponytail: 链路片段长度上限，防单模块吐出超长序列把注入撑爆；按需调高
_MAX_CHAIN = 12
_MAX_BRANCH = 8


def _module_of(chapter: dict) -> str:
    """模块名 = path 末段，去掉 FR-XXX-NNN 前缀；兼容两种 path 写法。"""
    parts = [p.strip() for p in str(chapter.get("path") or "").split(">") if p.strip()]
    seg = parts[-1] if parts else str(chapter.get("title") or "")
    return _FR_PREFIX.sub("", seg).strip()


def _role_chain(text: str) -> list[str]:
    """按出现顺序抽"角色+动作"，相邻去重。"""
    out: list[str] = []
    for m in _ROLE_ACTION.finditer(text):
        step = (m.group(1) + m.group(2)).strip()
        if not out or out[-1] != step:
            out.append(step)
    return out


def _component_chain(text: str) -> list[str]:
    """按首次出现顺序抽架构角色词。"""
    found = [(text.index(w), w) for w in _ARCH_ROLES if w in text]
    found.sort()
    return [w for _, w in found]


def _branches(text: str) -> list[str]:
    return [w for w in _BRANCH_WORDS if w in text]


def extract(chapters: dict) -> dict:
    """从章节库抽跨模块/跨角色链路片段。

    返回 {"fragments": [...], "module_count": n}。每个 fragment:
      module  模块名
      kind    "role"（角色接力）或 "component"（组件调用）
      chain   有序角色/组件步骤
      branches 分支词
      sources 章节号 provenance
    """
    by_module: dict[str, dict] = defaultdict(
        lambda: {"role": [], "component": [], "branches": [], "sources": []}
    )
    for num, ch in chapters.items():
        if not isinstance(ch, dict):
            continue
        text = str(ch.get("text") or "")
        title = str(ch.get("title") or "")
        src = str(ch.get("number") or num)
        bucket = by_module[_module_of(ch)]
        structured = any(mk in title for mk in _STRUCT_MARKERS)

        role = _role_chain(text) if structured else []
        comp = _component_chain(text)
        if role:
            bucket["role"].extend(role)
            bucket["sources"].append(src)
        if len(comp) >= 2:
            bucket["component"].extend(comp)
            bucket["sources"].append(src)

        if role or len(comp) >= 2:
            for w in _branches(text):
                if w not in bucket["branches"]:
                    bucket["branches"].append(w)

    fragments = []
    for module, b in by_module.items():
        if not b["sources"]:
            continue
        role = list(dict.fromkeys(b["role"]))
        comp = list(dict.fromkeys(b["component"]))
        # 角色链接力优先；没有才用组件调用链
        chain = role if len(role) >= 2 else comp
        if len(chain) < 2:
            continue
        fragments.append({
            "module": module,
            "kind": "role" if len(role) >= 2 else "component",
            "chain": chain[:_MAX_CHAIN],
            "branches": b["branches"][:_MAX_BRANCH],
            "sources": sorted(set(b["sources"])),
        })
    fragments.sort(key=lambda f: (-len(f["chain"]), f["module"]))
    return {"fragments": fragments, "module_count": len(fragments)}


def build_prompt_block(chapters: dict) -> str:
    """生成可注入首轮指令的链路片段块；无信号时逐字返回空串（缓存纪律）。"""
    fragments = extract(chapters)["fragments"]
    if not fragments:
        return ""
    lines = [
        "【跨模块/跨角色链路片段（来源章节号可追溯）】",
        "下列片段摘自需求文档，描述模块间或角色间接力关系。生成用例时请把它们",
        "串成端到端链路用例：发起方操作 → 处理方处理 → 结果回流 → 发起方按结果再操作；",
        "每个环节展开通过/驳回/生效/过期/撤销等分支，每条用例备注标注来源章节号。",
    ]
    for f in fragments:
        chain = " → ".join(f["chain"])
        br = ("；分支：" + "/".join(f["branches"])) if f["branches"] else ""
        lines.append("- [%s] %s：%s%s（来源 %s）" % (
            f["kind"], f["module"], chain, br, ",".join(f["sources"][:4])
        ))
    return "\n".join(lines)
