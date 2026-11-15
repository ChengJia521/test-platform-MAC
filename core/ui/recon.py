"""环境侦察：登录一次，把目标页的真实 role / name 收成 selector 映射表。

为什么必须有这一步（2026-10-27 实测）：翻译器只能「猜」定位器——文本对了、role
猜错，`get_by_role("button", name="车辆查询")` 在真实页面 count=0，每条用例第一步
就白等 30 秒。真实 DOM 是 `<li role="menuitem">`，role 只能实测得知。

流程（刻意复用脚本里的登录辅助，不重造一套登录）：
1. `login_template.LOGIN_HELPERS` 是生成脚本里那段 CORE+FLOW 源码，这里 exec 进
   独立命名空间后直接调 `_goto(page, url)`——SSO 跳转、语义选框、限流提示全部沿用
   已实测过的那份实现（改登录逻辑只改一处）；
2. **同一个已登录页面内遍历入口**（`recon_scan`）：默认上下文 → 每个 tab 点进去
   抓一遍（带 context），点不到/超时只记「未完成入口」，不拖垮整轮；
3. 每页合并写 `data/kb/selectors/<项目>/<页面>.json`，每个上下文各落一套
   全页截图 + DOM 快照；侧边菜单指向的其它页面自动入队（深度 1 层）。

登录次数的硬约束：同一账号**第 4 次起会被 Casdoor 限流 12 分钟**，所以本模块
一次调用只登录一次、失败不重试，并把服务端原话（「登录尝试次数过多…」）原样返回。
"""

from __future__ import annotations

import json
import os
import re
import time

from core.ui import recon_collect as rc
from core.ui import recon_entries as entries_mod
from core.ui import recon_path
from core.ui import recon_scan as scan
from core.ui import selectors
# 登录命名空间 / 环境档案在 recon_env（_login_ns 供脚本与 recon_fill 复用，此处再导出）；
# 对话框字段捕获在 recon_dialog。侦察本体只留「调度 + 走查」。
from core.ui.recon_dialog import _capture_dialogs
from core.ui.recon_env import _Skip, _env_profile, _login_ns  # noqa: F401

MAX_PAGES = 8           # 一次侦察最多几页：多页意味着多次导航，宁可分次跑
MAX_MENU = 4            # 最多顺着侧边菜单再走几个页面（tab 遍历本身已经够慢）
NAV_TIMEOUT = scan.NAV_TIMEOUT
IDLE_TIMEOUT = scan.IDLE_TIMEOUT


def _targets(landing: str, paths) -> list[str]:
    """目标页列表：首项固定为登录后落地的页面，其余去重后追加（最多 MAX_PAGES 页）。"""
    out = [landing or "/"]
    for raw in paths or []:
        path = str(raw or "").strip()
        if not path:
            continue
        if not path.startswith("/"):
            path = "/" + path
        if path not in out:
            out.append(path)
        if len(out) >= MAX_PAGES:
            break
    return out


def _group_artifacts(project: str, path: str, groups: list[dict], table: dict) -> list[dict]:
    """每个上下文的分组信息 + 快照文件（缓存复用与结果页都用这个形状）。"""
    out = []
    for g in groups or []:
        ctx = str(g.get("context") or "")
        shot, html = selectors.artifacts(project, path, ctx)
        out.append({"context": ctx, "label": str(g.get("label") or ctx or "默认页"),
                    "count": int(g.get("count") or 0),
                    "options": int(g.get("options") or 0),
                    "shot": shot if os.path.isfile(shot) else "",
                    "html": html if os.path.isfile(html) else ""})
    if not out:                                  # 老表没有 groups：整页当一组
        shot, html = selectors.artifacts(project, path, "")
        out.append({"context": "", "label": "默认页", "count": len(table or {}),
                    "options": 0,
                    "shot": shot if os.path.isfile(shot) else "",
                    "html": html if os.path.isfile(html) else ""})
    return out


def _cached_result(project: str) -> dict:
    """有效期内的映射表 → 直接还原成结果结构（不启浏览器、不登录）。

    这一步的意义是「省登录次数」：该站点第 4 次登录起会被锁 12 分钟，
    重复侦察同一项目没有任何收益。
    """
    out = []
    for item in selectors.pages(project):
        path, meta = item["page"], item["meta"]
        groups = _group_artifacts(project, path, meta.get("groups") or [], item["table"])
        out.append({"path": path, "url": str(meta.get("url") or ""),
                    "count": len(item["table"]), "table": item["table"],
                    "groups": groups, "skipped": [], "raw": 0,
                    "file": item["file"], "cached": True,
                    "shot": groups[0].get("shot", ""), "html": groups[0].get("html", "")})
    total = sum(p["count"] for p in out)
    return {"ok": bool(out), "cached": True, "login": "cached",
            "project": project, "pages": out, "entries": total,
            "contexts": sum(len(p.get("groups") or []) for p in out),
            "skipped": [], "map_files": [p["file"] for p in out], "elapsed": 0.0,
            "error": "" if out else "没有可复用的映射表"}


def _scan_path(page, project: str, path: str, url: str) -> dict:
    """走一页并落盘；失败只返回带 error 的条目，绝不抛到调用方。"""
    try:
        res = scan.scan_page(page, project, path, url)
    except Exception as e:                        # noqa: BLE001
        return {"path": path, "url": rc.abs_url(url, path), "count": 0, "table": {},
                "groups": [], "skipped": [], "raw": 0,
                "error": f"扫描失败：{type(e).__name__}: {e}"}
    # 下拉枚举值（C1）已在 `scan.collect_ctx` 里按上下文采完（每个 tab 现场采，
    # 否则 tab 内的下拉全被 is_visible 跳过）。这里不再补采——整页扫完时页面
    # 已回到默认视图，补采只会重复采默认上下文、还认错上下文。
    res["file"] = selectors.save_page(project, path, res.get("table") or {},
                                      url=res.get("url") or "", groups=res.get("groups"))
    res["groups"] = _group_artifacts(project, path, res.get("groups"), res.get("table"))
    # 选择器注册表：同页候选增量入册（source=recon，带快照引用）——
    # 翻译器「先查注册表，未命中才走降级链」的第二数据源。
    try:
        from core.ui import selector_registry as _reg
        entries = _reg.scan_page_dom(page, res.get("url") or url)
        if entries:
            _reg.merge(project, entries, source="recon")
            html = next((g.get("html") for g in (res.get("groups") or [])
                         if g.get("html")), "")
            if html:
                kb_root = os.path.dirname(selectors.map_file(project, path))
                _reg.attach_snapshot(
                    project,
                    [_reg.entry_key(e["path"], e["action"], e["target"])
                     for e in entries],
                    os.path.relpath(html, kb_root))
            res["registry"] = len(entries)
    except Exception as e:                        # noqa: BLE001  注册表失败不拦侦察
        res["registry"] = 0
        res["registry_error"] = f"{type(e).__name__}: {e}"
    # 真机侦察增强：把弹窗字段标签也采进证据库。对话框默认关闭、整页快照采不到，
    # 这里顺手打开可开对话框、把字段标签 HTML 落盘——page_evidence 的 glob('*.html')
    # 会自动纳入，弹窗字段的断言据此从「页面查无此词」翻成命中，不再落 TODO。
    # 纯通用形态（点 新增/编辑→出现弹窗容器），任一环节失败静默跳过，不阻断主扫描。
    try:
        res["dialogs"] = _capture_dialogs(page, project, path)
    except Exception:                             # noqa: BLE001
        res["dialogs"] = 0
    return res


def recon(project: str, url: str, paths=None, user: str = "", pwd: str = "",
          headed: bool = False, force: bool = False,
          follow_menus: bool = True, menu_hints: list | None = None,
          dialogs: bool = False, options: bool = False, **_kw) -> dict:
    """跑一次侦察。返回 {ok, pages:[…], login, map_files, elapsed, error}。

    dialogs/options 与 recon_bsk.recon 签名对齐后**有意忽略**：本后端每次走页都
    无条件采弹窗（_scan_path → _capture_dialogs）、下拉按上下文采完，没有开关可言。
    收下它们只为让 dispatch 的统一透传不炸（2026-11-15 实测 --dialogs 直接 TypeError）。

    失败一律返回 `ok=False` + 可读原因（不抛异常）：侦察是「生成前的可选增强」，
    它出错不能把整个页面打成 500。
    force=False（默认）时，若该项目的映射表全部在有效期内，直接复用、不登录。
    """
    if not force:
        state = selectors.summary(project)
        if state.get("ready") and not state.get("expired"):
            return _cached_result(project)   # 缓存命中：零 token 复用，无需 url
    # 配置驱动解析（零项目词）：地址 / 登录入口 / 账号优先取 env_profile，
    # 调用方显式传参时以其为准（便于临时覆盖）。任何项目只改配置不改代码。
    cfg = _env_profile(project)
    base_url = (url or "").strip() or str(cfg.get("base_url") or "").strip()
    login_cfg = cfg.get("login") or {}
    login_url = str(login_cfg.get("url") or "").strip() or base_url
    # 登录选择器配置（username_selector/password_selector/submit_selector），
    # 剔除 url/note 等非选择器字段，供 _fill_login 走配置驱动显式登录分支。
    login_sel = {k: v for k, v in login_cfg.items()
                 if k not in ("url", "note")}
    acc = (cfg.get("accounts") or [{}])[0] if cfg.get("accounts") else {}
    if not user:
        user = str(acc.get("user") or acc.get("username")
                   or acc.get("role") or "").strip()
    if not pwd:
        pwd = str(acc.get("password") or "").strip()
    if not base_url:
        return {"ok": False,
                "error": "没有被测地址：请在 env_profile.base_url 或 --url 填写测试地址"}
    started = time.time()
    try:
        from playwright.sync_api import sync_playwright
    except Exception as e:                      # noqa: BLE001
        return {"ok": False, "error": f"未安装 playwright（{e}），无法侦察"}

    pages_result: list[dict] = []
    # 登录态复用：有持久化态就直接带进 context（登录 0 次）；没有则登录后落盘。
    storage = os.environ.get("UI_STORAGE_STATE", "").strip()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=not headed)
            try:
                ctx = browser.new_context(
                    viewport={"width": 1440, "height": 900},
                    ignore_https_errors=True,
                    storage_state=(storage if storage and os.path.isfile(storage)
                                   and os.path.getsize(storage) > 2 else None))
                if storage and ctx.storage_state():
                    print("[storage] 侦察复用登录态 %s" % storage)
                page = ctx.new_page()
                page.set_default_timeout(15000)
                ns = _login_ns(base_url, user, pwd, login_sel)
                try:
                    ns["_goto"](page, login_url)
                except _Skip as e:              # 登录辅助主动放弃（限流/验证码/无账号）
                    return {"ok": False, "login": "skip",
                            "error": f"登录未完成：{e}"}
                except Exception as e:          # noqa: BLE001  导航失败
                    return {"ok": False, "login": "error",
                            "error": f"打开被测地址失败：{type(e).__name__}: {e}"}
                # _goto 内部已拦「登录后又被踢回登录页」，这里只兜底一次：
                # 有可见密码框说明拿到的页面根本不是业务页，采出来的表会全是登录页元素。
                if ns.get("_pwd_visible") and ns["_pwd_visible"](page):
                    return {"ok": False, "login": "failed",
                            "error": "仍停在登录页：账号密码未通过，或站点要求人工验证"}
                if storage and not ns.get("_STORAGE_LOADED"):
                    try:
                        ctx.storage_state(path=storage)
                        print("[storage] 侦察登录态已保存 %s" % storage)
                    except Exception as e:      # noqa: BLE001
                        print("[storage] 侦察登录态保存失败 %s: %s"
                              % (type(e).__name__, e))
                pages_result = _walk_site(page, project, base_url, paths, follow_menus, menu_hints)
            finally:
                browser.close()                 # 用完就关：不留孤儿 Chromium
    except Exception as e:                      # noqa: BLE001
        return {"ok": False, "error": f"浏览器启动失败：{type(e).__name__}: {e}",
                "pages": pages_result}

    ok_pages = [p for p in pages_result if not p.get("error")]
    error = "" if ok_pages else "没有采集到任何页面（地址可能不可达）"
    return {"ok": bool(ok_pages), "error": error, "project": project, "url": url,
            "login": "ok", "pages": pages_result,
            "skipped": [dict(s, path=p["path"]) for p in pages_result
                        for s in (p.get("skipped") or [])],
            "contexts": sum(len(p.get("groups") or []) for p in ok_pages),
            "map_files": [p["file"] for p in ok_pages if p.get("file")],
            "entries": sum(p["count"] for p in ok_pages),
            "elapsed": round(time.time() - started, 1)}


def _hint_first(menus: list[dict], hints: list[str]) -> list[dict]:
    """把菜单名命中提示词的排到前面（双向包含：菜单名含提示 或 提示含菜单名）。

    为什么需要：`_walk_site` 按侧边菜单**发现顺序**入队且封顶 MAX_MENU，
    这次要测的那几页常排在后面，一轮采不到，生成时就只能把控件真值写
    【待确认】（2026-11-14 实测：目标页没快照，控件真名只能退回 PRD 口径）。
    命中不了就原序返回，绝不因为提示词写得糙而漏采别的页。
    """
    if not hints:
        return list(menus or [])
    hit, rest = [], []
    for m in menus or []:
        name = str(m.get("name") or "").strip()
        if name and any(h in name or name in h for h in hints):
            hit.append(m)
        else:
            rest.append(m)
    return hit + rest


def _walk_site(page, project: str, url: str, paths, follow_menus: bool,
               menu_hints: list | None = None) -> list[dict]:
    """按队列走页面：登录落点 → 用户给的 paths → 顺路发现的侧边菜单页面（限 MAX_MENU）。

    menu_hints 是「这次要测哪几页」的菜单名片段（调用方从勾选章节带过来），
    只影响**走页顺序**，不影响采什么、不放宽 MAX_MENU/MAX_PAGES 上限。
    """
    hints = [str(h or "").strip() for h in (menu_hints or []) if str(h or "").strip()]
    landing = rc.path_of(page.url)
    queue = _targets(landing, paths)
    out: list[dict] = []
    menus_used = 0
    seen: set[str] = set()
    # 定向补采（2026-11-14）：需求原文写了菜单路径的，直接按路径点进去——
    # 侧边栏没有指向目标页的链接时（冷链「社会主体管理」实测 count=0），
    # 等 DOM 发现永远等不到。命中不了就返回空，行为与本改动前一致。
    prd_paths = recon_path.targets(project, hints) if hints else []
    prd_done = False
    while queue and len(out) < MAX_PAGES:
        path = queue.pop(0)
        if path in seen:
            continue
        seen.add(path)
        if rc.path_of(page.url) != path:
            try:
                page.goto(rc.abs_url(url, path), wait_until="domcontentloaded",
                          timeout=NAV_TIMEOUT)
            except Exception as e:              # noqa: BLE001
                out.append({"path": path, "url": rc.abs_url(url, path), "count": 0,
                            "table": {}, "groups": [], "skipped": [], "raw": 0,
                            "error": f"打不开：{type(e).__name__}"})
                continue
        res = _scan_path(page, project, path, url)
        out.append(res)
        if prd_paths and not prd_done:
            prd_done = True

            def _take(hit):
                # 当场扫：walk 继续往下点，页面会挪走，事后再扫就是别人的内容
                if hit in seen or len(out) >= MAX_PAGES:
                    return
                seen.add(hit)
                out.append(_scan_path(page, project, hit, url))

            recon_path.walk(page, prd_paths, take=_take)
        if not follow_menus or menus_used >= MAX_MENU or res.get("error"):
            continue
        for menu in _hint_first(res.get("menus") or [], hints):
            target = entries_mod.href_path(menu.get("href"))
            if target and target not in seen and target not in queue:
                queue.append(target)
                menus_used += 1
                if menus_used >= MAX_MENU:
                    break
    return out
