# -*- coding: utf-8 -*-
"""引用名的**形状判定**：看着像路径还是像数据值、组合名能不能放行（2026-12-01）。

从 `fact_refs` 拆出来：判据越修越多（分隔符变体、末段放宽、测试数据、解析残渣），
混在核对主干里会把那个文件顶过 400 行闸。这里只做「这个名字长什么样」，
不查证据、不认业务词。
"""
from __future__ import annotations

import re

# 导航路径「顶级菜单 > Tab > 功能点」：> › → - — － /
TRAIL_SPLIT = re.compile(r"\s*(?:>|›|→|[-—－/])\s*")

_SEP_ALTS = ("-", "/", " > ")
_FLOW_NO_RE = re.compile(r"^[^-－—]{1,8}[-－—]\d{1,3}$")
_DATA_HINT_RE = re.compile(r"\d|^测试|^临时|^新建|测试$")
_JUNK_REF_RE = re.compile(r"^\d{1,2}\s*[、.，,)）]")


def segs_of(name: str) -> list[str]:
    return [x for x in TRAIL_SPLIT.split(str(name or "")) if x]


def is_trail(name: str) -> bool:
    return len(segs_of(name)) >= 2


def is_flow_no(name: str) -> bool:
    """形如「X-2」的编号：流程/条款编号，不是页面上可点的模块。"""
    return bool(_FLOW_NO_RE.match(str(name or "")))


def is_junk_ref(name: str) -> bool:
    """「1、点击行内」：步骤序号被当成页面名的解析残渣。"""
    return bool(_JUNK_REF_RE.match(str(name or "")))


def looks_like_data(name: str) -> bool:
    """看着像「填进去的值」而不是「页面上的字段名」：编号、账号名、角色名。

    这类引用是测试数据，需求里当然查不到——记成「字段名编造」会让真编造淹没
    在噪声里（实测 16 处里 12 处是值）。
    """
    s = str(name or "").strip()
    return bool(s) and bool(_DATA_HINT_RE.search(s))


def grounded_variants(g, name: str, norm) -> bool:
    """分隔符不同的同一路径要不要算有据？要。

    PRD 写「甲组-乙功能」，真机菜单树是「甲组 > 乙功能」，用例照其中一种写。只按原样比对会把有据的路径全判成编造（实测 225 处），所以
    换个分隔符再核一次。只换分隔符、不裁字，编造的名字仍然核不到。
    """
    if g.grounded(name):
        return True
    for alt in _SEP_ALTS:
        try:
            v = re.sub(r"\s*(?:>|›|→|[-—－/])\s*", alt, str(name))
        except Exception:  # noqa: BLE001
            continue
        if v != name and g.grounded(v):
            return True
    return False


def last_seg_ok(name: str, g, real_names: set, menu_decl: set, norm,
                grounded_variants_fn=None) -> bool:
    """组合路径的末段（真功能名）是否有据：真机采到或 PRD 写过。

    「甲组 > 乙功能 > 丙环节」是 PRD 分组名 + 真机功能名拼的入口，分组层
    真机没采到（只采两层）。首段是真入口、末段有据 → 人点得到，只是路径不复原
    → 待补采；首段不是真入口（「乙流程-丁字段」）或末段查不到 → 仍算编造。
    """
    segs = segs_of(name)
    if len(segs) < 2:
        return False
    first, last = segs[0].strip(), segs[-1].strip()
    if not first or not last:
        return False
    if norm(first) not in menu_decl and norm(first) not in real_names:
        return False
    gv = grounded_variants_fn or (lambda _g, _n: g.grounded(_n))
    return norm(last) in real_names or gv(g, last)


# 需求里**明确声明为菜单/入口**的名字（`[甲菜单]进入菜单`、`点击【乙入口】`）。
# 导航路径的第一段必须是其中之一——否则就是「两个页面名拼起来」的假路径，
# 例如把章节标题「A/B」里的 `/` 换成 `-` 后当菜单写，真机上点不到。
#
# 2026-11-15 修：补半角/中文双引号，长度 12 → 30。真实 PRD 写的是
#   触发方式（入口）：内网"平台运营管理 → 用户与权限管理 → 社会主体管理"菜单
# 旧判据只认 [ 【 「 且限 12 字（整条路径 27 字），13 处声明一处都没认出；
# 路径首段进不了声明集合 → 逐段核对必失败 → 一份 115 条交付稿误报 93 处。
# 引号种类是**文档排版差异**，不是业务事实，判据该全收。
_QUOTE = r"[\[【「“‘\"'［『]"
_QUOTE_END = r"[\]】」”’\"'］』]"
_DECL_BODY = r"([^\]】」”’\"'］』]{2,30})"
_MENU_DECL = re.compile(
    _QUOTE + _DECL_BODY + _QUOTE_END + r"\s*(?:菜单|入口)"
    r"|点击\s*" + _QUOTE + _DECL_BODY + _QUOTE_END)


def menu_decl(requirement: str, norm) -> set[str]:
    """需求里声明为菜单/入口的名字（归一化）。

    除整串外还收**路径的每一段**：PRD 声明的是整条路径 `A → B → C`，
    用例里常只写其中一段（「经菜单「B」进入」），那段同样有出处。
    """
    out: set[str] = set()
    for m in _MENU_DECL.finditer(str(requirement or "")):
        tag = (m.group(1) or m.group(2) or "").strip()
        if not tag:
            continue
        out.add(norm(tag))
        for seg in segs_of(tag):
            seg = seg.strip()
            if len(seg) >= 2:
                out.add(norm(seg))
    return out


def declared_names(requirement: str) -> list[str]:
    """按出现顺序返回被声明为菜单/入口的**原文**名字（可读形态）。"""
    out: list[str] = []
    for m in _MENU_DECL.finditer(str(requirement or "")):
        tag = (m.group(1) or m.group(2) or "").strip()
        if tag and tag not in out:
            out.append(tag)
    return out


def fill_menus_by_entry(units: list[dict], chapters: dict) -> None:
    """真机菜单树没给值时，按需求自己声明的入口补单元「页面菜单」（2026-12-01）。

    用户口径：真机不是生成用例的前提。需求里的
    「触发方式（入口）：顶部导航"导出中心"入口」本身就是入口出处，比留空强；
    没声明入口的单元（PRD 写「无独立页面」）仍留空。
    """
    from core.generator.fact_guard import _norm

    for u in units:
        if u.get("menu"):
            continue
        text = "\n".join(str((chapters.get(k) or {}).get("text") or "")
                          for k in u.get("keys") or [])
        if "入口" not in text:
            continue
        declared = menu_decl(text, _norm)
        if not declared:
            continue
        for name in declared_names(text):
            if _norm(name) in declared:
                u["menu"] = name
                break
