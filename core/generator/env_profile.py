"""环境档案（env_profile）：PRD 与页面侦察**都拿不到**的环境事实。

为什么必须单列一层——侦察能回答「页面上有什么」，回答不了「这台环境里有什么资源」：

| 事实 | 侦察看得到吗 | 影响哪类用例 |
|---|---|---|
| 账号与角色 | 只看得到菜单项，看不到「谁是受限角色」 | 权限类：角色可见/不可见、越权拦截 |
| 已有测试数据 | 看不到（数据是运行期状态） | 前置条件写「已存在…」还是「先造数」 |
| 外部依赖开关 | 看不到（第三方接口、异步任务） | 依赖类场景是可测还是阻塞 |

平台纪律：**没填的一律不注入、不推测**。缺什么交给待澄清机制追问，
绝不替用户编一个账号名、数据条数或依赖状态——那是「胡编硬造」的入口。

通用性：结构是「地址 / 角色 / 数据集 / 依赖」四类，任何 Web 系统都有；
不含任何业务词（模板示例用「角色甲」「数据集甲」）。
"""

from __future__ import annotations

BUDGET = 600                      # 注入预算（与页面事实同量级，护住体积闸）
NAME = "env_profile.json"

__all__ = ["load", "facts", "known_names", "summary", "has_profile"]


def load(project: str) -> dict:
    """读项目环境档案；没有/坏文件一律返回 {}（可选增强，不许挡主流程）。"""
    try:
        from core import project_config as _pc
        data = _pc.load(project, NAME, None, cache=False)
    except Exception:                        # noqa: BLE001
        return {}
    return data if isinstance(data, dict) else {}


def _join(name, note) -> str:
    n, d = str(name or "").strip(), str(note or "").strip()
    return f"{n}（{d}）" if n and d else n


def _dep(d: dict) -> str:
    name = str(d.get("name") or "").strip()
    if not name:
        return ""
    av = d.get("available")
    if isinstance(av, bool):
        name += "（可用）" if av else "（不可用）"
    note = str(d.get("note") or "").strip()
    return f"{name}：{note}" if note else name


def _rows(p: dict) -> list[tuple[str, str]]:
    """档案 → (标签, 内容) 列表；空档案返回 []（调用方据此判「未配置」）。"""
    out: list[tuple[str, str]] = []
    url = str(p.get("base_url") or "").strip()
    if url:
        out.append(("环境地址", url))
    accounts = [a for a in (p.get("accounts") or []) if isinstance(a, dict)]
    roles = [_join(a.get("role"), a.get("note")) for a in accounts
             if str(a.get("role") or "").strip()]
    if roles:
        out.append(("可用角色", "、".join(roles)))
    sets = p.get("data_sets")
    if isinstance(sets, dict) and sets:
        out.append(("可用数据", "、".join(_join(k, v) for k, v in sets.items())))
    deps = [_dep(d) for d in (p.get("deps") or []) if isinstance(d, dict)]
    deps = [x for x in deps if x]
    if deps:
        out.append(("外部依赖", "、".join(deps)))
    return out


def has_profile(project: str) -> bool:
    return bool(_rows(load(project)))


def facts(project: str, budget: int = BUDGET) -> str:
    """档案注入段（首轮指令用）；未配置返回空串，提示词逐字不变。

    格式固定为「- 标签：内容」——调用方与单测都依赖这个形状，改措辞要同步测试。
    """
    rows = _rows(load(project))
    if not rows:
        return ""
    head = "## 环境档案（项目配置的环境事实，可直接写进前置条件与权限场景）"
    tail = "档案里没列出的角色/数据/依赖一律不要编造，缺的标【待确认】。"
    out = head
    added = False
    for label, text in rows:
        line = f"- {label}：{text}"
        if len(out) + len(line) + len(tail) + 2 > budget:
            break                          # 预算截断：丢尾不截半句
        out += "\n" + line
        added = True
    return out + "\n" + tail if added else ""


def known_names(project: str) -> set[str]:
    """档案里出现的角色/数据集/依赖名（给环境核对当豁免词，避免误报取值越界）。"""
    p = load(project)
    out: set[str] = set()
    for a in p.get("accounts") or []:
        if isinstance(a, dict):
            out.add(str(a.get("role") or "").strip())
    sets = p.get("data_sets")
    if isinstance(sets, dict):
        out.update(str(k).strip() for k in sets)
    for d in p.get("deps") or []:
        if isinstance(d, dict):
            out.add(str(d.get("name") or "").strip())
    out.discard("")
    return out


def summary(project: str) -> str:
    """自检表用的一行结论：明确区分「未配置」与「配置了几项」。"""
    p = load(project)
    if not _rows(p):
        return "未配置（权限/数据/依赖类场景会进待澄清）"
    n_acc = sum(1 for a in (p.get("accounts") or [])
                if isinstance(a, dict) and str(a.get("role") or "").strip())
    sets = p.get("data_sets")
    n_set = len(sets) if isinstance(sets, dict) else 0
    n_dep = sum(1 for d in (p.get("deps") or [])
                if isinstance(d, dict) and str(d.get("name") or "").strip())
    return f"已配置（{n_acc} 个角色 / {n_set} 项数据 / {n_dep} 个依赖）"
