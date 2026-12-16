"""selector 映射表的**存储层**：路径约定、读写、有效期、项目级合并与摘要。

拆出单独文件的原因：查表打分与记账（core/ui/selectors.py）逻辑已经很密，
再把目录/JSON/过期这些搬过去就会超 300 行（单文件 ≤300 行的约定）。

目录约定（纯 JSON，可手工编辑，重跑侦察覆盖）：

    data/kb/selectors/<项目>/<页面>.json
    {
      "_meta": {"project": "<项目名>", "page": "/<页面路径>",
                "url": "http://…/<页面路径>", "recon_at": "2026-10-27 15:12:03",
                "ttl_days": 7, "count": 63},
      "查询":   {"role": "menuitem", "name": "查询", "count": 1},
      "名称":   {"role": "textbox", "name": "请输入名称",
                "placeholder": "请输入名称", "label": "名称", "count": 1}
    }

同目录还放 `<页面>.png`（全页截图）与 `<页面>.html`（DOM 快照）作为侦察证据。
"""

from __future__ import annotations

import json
import os
import re
import time

MAP_ROOT = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "data", "kb", "selectors")


def _base(root: str = "") -> str:
    return os.path.join(root, "data", "kb", "selectors") if root else MAP_ROOT
META_KEY = "_meta"
TTL_DAYS = 7            # 映射表有效期：超过就提示重新侦察（不阻断生成）
TIME_FMT = "%Y-%m-%d %H:%M:%S"
# 写进脚本的字段白名单：只放 str/int，`repr()` 出去就是合法 Python 字面量
# （JSON 的 true/false 是小写，直接 dumps 进脚本会 SyntaxError）。
ENTRY_KEYS = ("role", "name", "label", "placeholder", "id", "name_attr",
              "aria_label", "href", "count", "tag", "context",
              # 表单控件约束（2026-11-11 新增）：值级深探采集，生成器据此造边界值、
              # 把「长度/格式/范围」类校验从【待确认】降级成可判定预期。空值不写（clean_entry 过滤）。
              "input_type", "maxlength", "required", "pattern", "min", "max", "step",
              # 手工条目（manual=true）重跑侦察不覆盖；source 记「补侦察」在哪个页面抓到的。
              # cls/panel 是自定义下拉容器（u-select 等）的容器类与面板类型。
              # kind/name_src/title 是纯图标按钮的：kind=icon-btn + 显示名来源。
              # options 是下拉枚举值（C1 recon_options 合并进来），list[str]。
              # dom_seq 是下拉容器在文档里的序位（表按保留优先级重排过，序位是
              # 两侧唯一能对上「第几个下拉」的事实）。
              "manual", "source", "frame", "cls", "panel", "kind", "name_src",
              "title", "options", "dom_seq", "ctl")
# 同名字段在不同 tab 下并存时的键后缀：「车牌号」与「车牌号@历史轨迹」。
# 为什么不用嵌套结构：老表是扁平的、可手工编辑，改结构会让旧表读不出来；
# 加后缀既能并存、又保持「键 → 条目」的原样形状（旧条目没有 context = 默认上下文）。
CTX_SEP = "@"


def base_key(key: str) -> str:
    """「车牌号@历史轨迹」→「车牌号」：查表打分只认名字本身，后缀只用于区分。"""
    s = str(key or "")
    return s.split(CTX_SEP, 1)[0] if CTX_SEP in s else s


def scoped_key(name: str, context: str, taken) -> str:
    """给条目分配键：默认上下文用原名；同名的已被别的上下文占了才加后缀。"""
    name = str(name or "")
    if not context or name not in taken:
        return name
    key = f"{name}{CTX_SEP}{context}"
    i = 2
    while key in taken:
        key = f"{name}{CTX_SEP}{context}{CTX_SEP}{i}"
        i += 1
    return key


def page_name(path: str) -> str:
    """页面路径 → 文件名：「/vehicle-query」→「vehicle-query」，「/」→「index」。"""
    s = re.sub(r"[^0-9A-Za-z\u4e00-\u9fff._-]+", "-", str(path or "").strip())
    s = s.strip("-._") or "index"
    return s[:60]


def safe_project(project: str) -> str:
    """项目名当目录名用：去掉路径分隔符等非法字符，空则「未命名项目」。"""
    s = re.sub(r'[\\/:*?"<>|\r\n\t]+', "-", str(project or "").strip()).strip(". ")
    return s or "未命名项目"


def map_file(project: str, path: str, root: str = "") -> str:
    """data/kb/selectors/<项目>/<页面>.json（不创建目录）。"""
    return os.path.join(_base(root), safe_project(project), page_name(path) + ".json")


def artifacts(project: str, path: str, context: str = "",
              root: str = "") -> tuple[str, str]:
    """页面快照落盘路径：(截图 png, DOM html)，与映射表同目录便于一起归档。

    带上下文时文件名加后缀（`vehicle-query.历史轨迹.png`）：同一个页面路径下
    每个 tab 都要落一张证据，否则「历史轨迹」的截图会覆盖掉默认页那张。
    """
    base = os.path.splitext(map_file(project, path, root))[0]
    if context:
        base += "." + page_name(context)
    return base + ".png", base + ".html"


def read_json(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def entries_of(table: dict) -> dict:
    """去掉 `_meta` 后的纯条目；顺带把非 dict 的值滤掉（手改坏的容错）。"""
    return {k: v for k, v in (table or {}).items()
            if k != META_KEY and isinstance(v, dict)}


def clean_entry(entry: dict) -> dict:
    """只留白名单键、值统一成 str/int，保证注入脚本时 repr() 可直接用。"""
    out = {}
    for k in ENTRY_KEYS:
        if k not in entry:
            continue
        val = entry[k]
        if isinstance(val, bool):
            # manual 要原样写成 JSON true（人读得懂、也便于手工核对）；
            # 其余 bool 仍转 int，避免注入脚本时出现意外的 Python 常量。
            out[k] = val if k == "manual" else int(val)
        elif k == "options" and isinstance(val, list):
            # 下拉枚举值（C1）：list[str]，采集侧已归一，这里只兜底保类型——
            # 不洗掉（2026-11-01 踩过：白名单漏了 options，合并成功也被落盘清空）。
            from core.ui import recon_options as _ro
            opts = _ro.normalize(val)
            if opts:
                out[k] = opts
        elif isinstance(val, (int, str)) and k != "options":
            # options 只认列表（上面分支）；手改坏的字符串值整键丢弃。
            if k == "manual":
                out[k] = bool(val)
            else:
                out[k] = str(val) if k not in ("count", "dom_seq") else int(val)
    return out


def load_page(project: str, path: str, root: str = "") -> dict:
    """读一页的映射表；文件缺失/损坏一律返回 {}（侦察是可选增强，不许挡主流程）。

    **单一映射表兜底**：侦察按导航路径命名文件（首页是 `index.json`），而生成
    按用例的「页面菜单」取名——单页应用两者永远对不上，实测换域项目「侦察成功
    但命中 0 条」。所以：精确文件不存在、且该项目只有一张映射表时，用那一张。
    多张表时不做任何猜测（拿错页的表比没有更糟）。
    """
    got = read_json(map_file(project, path, root))
    if got:
        return got
    base = os.path.join(_base(root), safe_project(project))
    try:
        files = [f for f in os.listdir(base) if f.endswith(".json")]
    except OSError:
        return {}
    if len(files) != 1:
        return {}
    return read_json(os.path.join(base, files[0]))


def save_page(project: str, path: str, table: dict, url: str = "",
              groups: list | None = None, root: str = "") -> str:
    """写一页的映射表，返回文件路径。`_meta` 里的侦察时间/条数由这里统一维护。

    groups = 本次遍历到的上下文分组 [{context, label, count, skipped}]，
    只用于结果页展示（「实时位置 N 个 / 历史轨迹 M 个」）与缓存复用时的还原，
    查表不依赖它——条目自身带 context。
    """
    dest = map_file(project, path, root)
    # 手工补的条目（manual=true）优先：重跑侦察 / 补侦察只更新实测条目，
    # 绝不拿本次采集结果覆盖人已经核对过的 role。手工条目要删就自己去掉该键。
    kept_manual = {k: v for k, v in entries_of(read_json(dest)).items()
                   if v.get("manual")}
    body = {k: clean_entry(v) for k, v in entries_of(table).items()}
    body.update({k: clean_entry(v) for k, v in kept_manual.items()})
    meta = {"project": safe_project(project), "page": str(path or "/"),
            "url": str(url or ""), "recon_at": time.strftime(TIME_FMT),
            "ttl_days": TTL_DAYS, "count": len(body)}
    if groups:
        meta["groups"] = [{"context": str(g.get("context") or ""),
                           "label": str(g.get("label") or ""),
                           "count": int(g.get("count") or 0),
                           # 该上下文采到几个下拉枚举值：结果页要说清「这个 tab
                           # 有几个下拉、采到多少取值」，否则「采了没有」看不出来
                           "options": int(g.get("options") or 0)}
                          for g in groups if isinstance(g, dict)]
    try:
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, "w", encoding="utf-8") as f:
            json.dump({META_KEY: meta, **body}, f, ensure_ascii=False, indent=1)
    except OSError:
        return ""
    return dest


def age_days(meta: dict) -> float:
    """距上次侦察的天数；解析不了当「很旧」（返回一个大数）。"""
    try:
        stamp = time.mktime(time.strptime(str(meta.get("recon_at") or ""), TIME_FMT))
    except (ValueError, OverflowError):
        return 10 ** 6
    return max(0.0, (time.time() - stamp) / 86400.0)


def is_expired(meta: dict) -> bool:
    ttl = meta.get("ttl_days")
    ttl = TTL_DAYS if not isinstance(ttl, (int, float)) else float(ttl)
    return age_days(meta) > ttl


def project_files(project: str, root: str = "") -> list[str]:
    """该项目下所有映射表文件（按文件名排序，保证合并结果稳定）。"""
    d = os.path.join(_base(root), safe_project(project))
    try:
        names = sorted(n for n in os.listdir(d) if n.endswith(".json"))
    except OSError:
        return []
    return [os.path.join(d, n) for n in names]


def load_project(project: str, root: str = "") -> tuple[dict, list[dict]]:
    """合并项目的全部页面映射表：返回 (条目表, 各页 _meta 列表)。

    同名键以**先读到的那页**为准（侧边栏菜单每页都在，各页一致；冲突时不覆盖，
    避免后一页把前一页实测到的 role 改掉）。
    """
    table, metas = {}, []
    for f in project_files(project, root):
        raw = read_json(f)
        meta = raw.get(META_KEY) if isinstance(raw.get(META_KEY), dict) else {}
        if meta:
            metas.append(meta)
        for k, v in entries_of(raw).items():
            table.setdefault(k, v)
    return table, metas


def pages(project: str, root: str = "") -> list[dict]:
    """逐页返回 [{page, table, meta, file}]，供「复用缓存」时还原预览。"""
    out = []
    for f in project_files(project, root):
        raw = read_json(f)
        meta = raw.get(META_KEY) if isinstance(raw.get(META_KEY), dict) else {}
        out.append({"page": str(meta.get("page") or page_name(f)),
                    "table": entries_of(raw), "meta": meta, "file": f})
    return out


def miss_file(project: str, date: str = "") -> str:
    """未命中复盘文件：data/projects/<项目>/recon-miss-<YYYYMMDD>.json。"""
    projects = os.path.join(os.path.dirname(os.path.dirname(MAP_ROOT)), "projects")
    return os.path.join(projects, safe_project(project),
                        "recon-miss-%s.json" % (date or time.strftime("%Y%m%d")))


def save_misses(project: str, report: dict) -> str:
    """把本次生成的未命中明细落盘，供复盘「哪些用例步骤写得太口语化」。

    覆盖当天同名文件：复盘看的是最近一次生成的真实口径，不累积历史噪声。
    """
    if not project or not (report.get("total") or report.get("miss_items")):
        return ""
    dest = miss_file(project)
    payload = {"project": safe_project(project),
               "generated_at": time.strftime(TIME_FMT),
               "hit": report.get("hit", 0), "miss": report.get("miss", 0),
               "total": report.get("total", 0), "rate": report.get("rate", 0),
               "misses": report.get("miss_items") or [],
               "unimplemented": report.get("unimplemented") or [],
               "manual": report.get("manual") or []}
    try:
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=1)
    except OSError:
        return ""
    return dest


def summary(project: str, root: str = "") -> dict:
    """给页面用的一句话状态：有没有表、几页、几条、是否过期、几个上下文。"""
    files = project_files(project, root)
    table, metas = load_project(project, root)
    expired = bool(metas) and all(is_expired(m) for m in metas)
    groups = []
    for m in metas:
        for g in (m.get("groups") or []):
            if isinstance(g, dict):
                groups.append(g)
    return {"ready": bool(table), "files": len(files), "entries": len(table),
            "expired": expired, "contexts": len(groups), "groups": groups,
            "recon_at": max((str(m.get("recon_at") or "") for m in metas), default=""),
            "pages": [str(m.get("page") or "") for m in metas]}
