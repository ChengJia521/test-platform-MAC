"""章节选择 → Agent 需求输入 的统一拼装层（web 与 CLI 共用一份真源）。

背景：web 端「勾章节生成」的拼接规则原先只写在 `web/app2.py`，命令行只能整份
PRD 一把梭——同一套平台两种口径，换个入口就漂移（web 能按章节省钱，脚本不能）。
抽到这里后 web 与 CLI 走同一份规则；以后新增入口（批处理、MCP 调用）直接复用。

职责边界：
- 只认「章节号 → {title, text}」这种结构，不认识任何具体页面/功能名；业务词只
  许留在项目配置里，不进通用层（否则换项目串味）。
- 只负责**拼字符串**：章节选择、依赖扩展、背景/重点分段。切块、调模型、落盘
  都在下游，不在本模块。

三种拼法（与 web 端历史行为逐字一致，web 已改为调用本模块）：
- 只有章节：勾中章节即主体，不加任何标签；
- 章节 + 变更：章节作背景基线，变更作本次重点；
- 只有变更：变更即主体。

「依赖扩展」是本节新增能力，默认关闭以免改变 web 既有行为；命令行按章节生成
时默认开启：把选中章节正文里**引用到的其他章节号**作为背景一起带上，只作上下文、
不为它生成用例（解决「勾了 A 章但 A 依赖 B 章」的上下文缺失问题）。
"""

from __future__ import annotations

import json
import os
import re

# 与 web/app2.py 历史常量逐字一致；web 已 re-export 这两个名字给既有测试/页面。
BASELINE_LABEL = ("【完整需求·背景基线，仅供补全上下文（依赖/关联/回归），"
                  "不要为它全量生成用例】")
CHANGE_LABEL = "【本次发版改动·本次测试重点，优先为它设计用例】"

_TAIL = "\n\n补充要求：正向/异常/边界三类都要覆盖。"

# 章节号形态：至少两级数字（3.1 / 3.1.1.4.1）。前后不许贴数字或点，避免把
# 「1.5 倍」「1000.5」这类普通数值误当成章节号。
_REF_RE = re.compile(r"(?<![\d.])(\d+(?:\.\d+)+)(?![\d.])")

_SPLIT_RE = re.compile(r"[,，;；、\s]+")


def load_chapters(project: str) -> dict:
    """读本项目已解析的章节（`data/kb/prd_baseline_chapters/<项目>.json`）。

    只读本项目自己那份，绝不回退 `_shared`——章节是项目专属资产，串项目就是
    把别人需求喂给本项目的模型。
    """
    from core import kb_store
    return kb_store.load_own("prd_baseline_chapters", str(project or "").strip())


def normalize_keys(raw, chapters) -> list[str]:
    """把「3.1,3.2 / 3.1 3.2 / 中文逗号顿号」等写法规整成合法且保序去重的 key。

    非法（不在 chapters 里的）一律丢弃——宁缺勿造，绝不替用户猜章节。
    """
    if isinstance(raw, str):
        parts = _SPLIT_RE.split(raw.strip())
    else:
        parts = [str(x) for x in (raw or [])]
    out, seen = [], set()
    for p in parts:
        k = str(p).strip()
        if not k or k in seen or k not in chapters:
            continue
        out.append(k)
        seen.add(k)
    return out


def _seg(k: str, chapters: dict) -> str:
    """章节 → 提示词片段；结构节标注**所属功能**，防它被当成模块名。

    真机实测（2026-11-11）：勾选的子章节若是「（6）字段与业务规则」这类
    模板结构节，模型会把它当模块名，交付稿「页面菜单」列就成了
    「产品 > （6）字段与业务规则」——评审找不到这个页面，用例也没法派出去。
    功能名由 `gen_plan.hint_of` 按章节号前缀还原（存量数据的功能层标题已被
    解析器丢掉，但前缀关系还在），提示词只说归属，不替模型改标题。
    """
    ch = chapters.get(k) or {}
    title = str(ch.get("title", "") or "")
    hint = ""
    try:
        from core.generator import sections as _s
        if _s.is_section_title(title):
            from core.generator import gen_plan as _gp
            fn = _gp.hint_of(k, chapters)
            if fn:
                # 只留归属，不再写「模块名请用功能名」这类指令：指令会被模型
                # 原样抄进标题/页面菜单（2026-11-16 实测 15 个 sheet 全是它）。
                hint = f"所属功能：{fn}。"
    except Exception:                     # noqa: BLE001  提示失败不影响拼装
        hint = ""
    # 说明单独一行，不塞进标题：标题会被切块器当成单元名、被模型当成页面名，
    # 之前塞进标题导致交付稿的模块列/页面菜单列全是这句说明（2026-11-16 实测）。
    head = f"【{k} {title}】"
    if hint:
        head += "\n" + hint.strip("（）")
    return f"{head}\n{ch.get('text', '')}"


def function_map(keys: list[str], chapters: dict) -> dict[str, str]:
    """章节号前缀（4.2）→ 所属功能名（运踪授权）。给生成侧写模块列用。"""
    out: dict[str, str] = {}
    for k in keys:
        ch = chapters.get(k) or {}
        try:
            from core.generator import sections as _s
            if not _s.is_section_title(str(ch.get("title", "") or "")):
                continue
            from core.generator import gen_plan as _gp
            fn = _gp.hint_of(k, chapters)
        except Exception:                 # noqa: BLE001
            fn = ""
        if fn:
            out[k.rsplit(".", 1)[0] if "." in k else k] = fn
    return out


def build_requirement(keys: list[str], chapters: dict, extra: str = "",
                      change_text: str = "") -> str:
    """web 端历史口径（逐字一致）。不在此做依赖扩展，保持既有行为不变。"""
    body = "\n\n".join(_seg(k, chapters) for k in keys)
    tail = _TAIL
    if extra:
        tail += f"\n用户补充约束：{extra}"
    change_text = (change_text or "").strip()
    if not change_text:
        return body + tail if body else ""
    segs = [CHANGE_LABEL + "\n" + change_text]
    if body:
        segs.insert(0, BASELINE_LABEL + "\n" + body)
    return "\n\n".join(segs) + tail


def find_references(keys: list[str], chapters: dict) -> list[str]:
    """选中章节正文里**引用到的其他章节号**（只保留真实存在的章节，宁缺勿造）。

    返回按 chapters 原顺序排列的 key 列表（稳定顺序，便于复现与核对）。
    同功能兄弟子节**不在**这里（默认开启的依赖扩展会把整块功能带进背景：
    勾「功能描述」就带进「字段与业务规则」）；本批常驻的兄弟子节由调用方用
    `sibling_sections` 显式加进 background。
    """
    have = set(keys)
    hits: set[str] = set()
    for k in keys:
        text = str((chapters.get(k) or {}).get("text", ""))
        for m in _REF_RE.findall(text):
            if m in chapters and m not in have:
                hits.add(m)
    return [k for k in chapters if k in hits]


def _scope_hint(keys: list[str], has_bg: bool) -> str:
    """重点段的归属标注：点名本批章节，并说明其余段只是背景。

    实测（某项目 4.1 一章）：只写「只为本章生成用例」时，模型仍把同功能别的
    子节、乃至别的功能的字段和操作当成本页的（「第 2 页列表/点击下一步」）。
    所以除了说「只为本章」，还要说「背景不是本页」——只说能生成什么，不说
    不能写什么，等于没设边界。不点名任何业务词。
    """
    own = "、".join(keys) or "本章"
    # 行首用【】：这一段是写给模型的指令，不该被需求点抽取当成需求（放在行首
    # 普通文字里会被切成一条「本次只为第 4.1.1 章生成用例…」的永远盖不住的点）。
    hint = (f"【【测试范围】本次只为第 {own} 章生成用例。本章的要求以本段为准；"
            "本段落之外的内容（含同功能其它子节）只是理解上下文，"
            "写用例时只在原文明确属于本页的地方取材。")
    if has_bg:
        hint += "背景段不是本页，不得按其内容编写用例。"
    return hint + "】"


def sibling_sections(keys: list[str], chapters: dict) -> list[str]:
    """同功能下的兄弟子章节（直接父节点相同），**只当背景**。

    章节库按子节拆分存档（功能描述 / 主流程 / 字段与业务规则…），子节原文里的
    「见 X.Y.Z」常被解析时丢掉。只认逐字引用时，勾了「功能描述」就只想让模型
    读描述，字段表整块缺失——模型只能凭印象补字段与规则。这些子节只作为背景
    上下文，不为它们单独生成用例。
    """
    have = set(keys)
    hits: set[str] = set()
    for k in keys:
        parent = k.rsplit(".", 1)[0] if "." in k else ""
        if not parent:
            continue
        for c in chapters:
            if c != k and c.startswith(parent + ".") \
                    and "." not in c[len(parent) + 1:] and c not in have:
                hits.add(c)
    return [k for k in chapters if k in hits]


def compose(keys: list[str], chapters: dict, extra: str = "",
            change_text: str = "", background: list[str] | None = None,
            with_deps: bool = False, brief: bool = False) -> str:
    """统一入口：勾中章节=重点，依赖/额外背景=背景，变更=重点补充。

    with_deps=True 时把「被引用章节」（find_references）与 `background` 显式指定
    的章节一起作为背景带上；重点仍是 keys，**只为 keys 生成用例**。
    无背景时退化为 build_requirement，与 web 端历史行为完全一致。

    brief=True：只是给模型定位章节用的背景摘要，不追加「三类都要覆盖」——
    某章单独抽需求点时，这段摘要的末尾几句会被当成需求说明，分母里凭空多出
    永远盖不住的条目（2026-12-09 实测未覆盖清单里出现「补充要求…」这类句子）。
    """
    bg: list[str] = []
    if with_deps:
        bg = find_references(keys, chapters)
    for k in (background or []):
        k = str(k).strip()
        if k in chapters and k not in keys and k not in bg:
            bg.append(k)
    bg = [k for k in chapters if k in set(bg)]      # 按原顺序稳定排列
    if not bg:
        if brief:
            return "\n\n".join(_seg(k, chapters) for k in keys)
        return build_requirement(keys, chapters, extra, change_text)
    if brief:
        return "\n\n".join(_seg(k, chapters) for k in keys + bg)

    focus_body = "\n\n".join(_seg(k, chapters) for k in keys)
    focus_body += "\n" + _scope_hint(keys, has_bg=True)
    bg_body = "\n\n".join(_seg(k, chapters) for k in bg)
    segs = [BASELINE_LABEL + "\n" + bg_body,
            CHANGE_LABEL + "\n" + focus_body]
    change_text = (change_text or "").strip()
    if change_text:
        segs.append(change_text)
    tail = _TAIL
    if extra:
        tail += f"\n用户补充约束：{extra}"
    return "\n\n".join(segs) + tail


def load_default_background(project: str) -> list[str]:
    """项目适配层：读 `data/projects/<项目>/config/chapter_scope.json` 的
    `default_background`（章节号列表）。没有就返回空——不猜、不硬编码。

    项目差异的唯一落点：哪个项目要常驻哪些横切章节（全局提示/枚举/安全…）
    写在该项目配置里，通用代码只负责读；换项目只改配置，不动代码。
    """
    project = str(project or "").strip()
    if not project:
        return []
    try:
        from core import store
        p = os.path.join(store.ROOT, "data", "projects", store.safe_name(project),
                         "config", "chapter_scope.json")
        if not os.path.isfile(p):
            return []
        with open(p, encoding="utf-8") as fh:
            data = json.load(fh)
        val = data.get("default_background") if isinstance(data, dict) else None
        return [str(x).strip() for x in (val or []) if str(x).strip()]
    except Exception:            # noqa: BLE001  配置读失败不许拖垮生成链路
        return []


def scoped_requirement(project: str, scope_keys: list[str]) -> str:
    """本次生成范围的正文（只含勾选章节及其子章节，不掺背景依赖）。

    自检页的「需求点账本/规则台账」与覆盖缺口统计必须用同一分母：两处各取一份
    正文时，台账按全量抽点（含其它章节与头信息表），缺口统计按勾选章节抽点，
    同一张自检页就会出现两个分母，台账那行必然显得覆盖极低（2026-12-14 实测
    151 点 vs 80 点，直接把这批产物判成 reject）。
    """
    chapters = load_chapters(project) if project else {}
    if not chapters:
        return ""
    keys = [k for k in chapters
            if any(k == s or k.startswith(str(s) + ".") for s in (scope_keys or []))]
    return build_requirement(keys, chapters) if keys else ""


def full_requirement(project: str) -> str:
    """整个项目的需求原文（供离线定版：没有用户勾选，就把全部章节当重点）。

    为什么需要（2026-11-16）：`scripts/case_finalize.py` 落盘时只传了项目名，
    `meta["requirement"]` 为空，自检页的 A 维度「可溯源」只能按最差计 0 分、
    事实/方法类追问也一条都产不出来。存量用例文件本身不带需求原文，所以从
    项目知识库（章节资产）重建一份——勾选范围未知时，全量就是最保守的口径。

    读不到章节资产时返回空串，调用方照旧按「无需求基线」处理，不报错。
    """
    project = str(project or "").strip()
    if not project:
        return ""
    chapters = load_chapters(project)
    if not chapters:
        return ""
    keys = [k for k in chapters if (chapters.get(k) or {}).get("text")]
    if not keys:
        return ""
    return compose(keys, chapters, background=load_default_background(project))
