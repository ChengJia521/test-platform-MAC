# -*- coding: utf-8 -*-
"""真机路由表发现：直接问前端框架「你这个站点有哪些页面」。

为什么这么做（2026-11-11 真机实测）：按菜单点一遍拿路由有三个硬伤——
菜单项要逐级展开、点完页面结构变化让快照编号重排、直达页没有菜单入口。
实测同一份菜单树点 10 次只拿到 4 条对的路由（还点串了），而读路由表一次
拿到 74 条（含 4 个菜单里点不到的功能页）。路由表是**只读**的，不点、不填、
不触发任何业务动作，比点菜单更安全。

通用性：这是「Vue 系单页应用」的通用能力，不是某个项目的适配——
Vue3（`__vue_app__.config.globalProperties.$router`）与 Vue2（`__vue__.router`）
都能读；拿不到就返回空，由调用方退回点菜单（`scripts/bsk_routes.py` 里有兜底）。
零业务词、零项目名、零 URL 硬编码。

产物：`data/kb/selectors/<项目>/bsk_routes.json`，形状沿用既有约定，下游零改动。
"""

from __future__ import annotations

import json
import os
import re
import time

# 结构性路由（登录/跳转/错误页）不算功能页面：这是 Web 通用约定，不是业务词。
_SKIP = re.compile(r"/(login|logout|signin|signout|redirect|callback|sso|error)(/|$)"
                   r"|^/(?:4\d\d|5\d\d)$", re.I)


ROUTER_JS = r"""
() => {
  const out = {source: '', routes: [], errs: []};
  const seen = new Set();
  const push = (list, tag) => {
    for (const x of list || []) {
      const p = String((x && (x.path || x.fullPath)) || '');
      if (!p || seen.has(p)) continue;
      seen.add(p);
      const meta = (x && x.meta) || {};
      out.routes.push({
        path: p,
        name: String((x && x.name) || ''),
        title: String(meta.title || meta.name || meta.label || '')
      });
    }
    if (out.routes.length) out.source = tag;
  };
  const els = [document.querySelector('#app'), document.querySelector('#root'),
               document.body && document.body.firstElementChild];
  for (const el of els) {
    if (!el) continue;
    try {                                   // Vue3 + vue-router4
      const app = el.__vue_app__;
      const gp = app && app.config && app.config.globalProperties;
      const rt = gp && gp.$router;
      if (rt) {
        push(rt.getRoutes ? rt.getRoutes() : (rt.options || {}).routes, 'vue3');
        if (out.routes.length) return out;
      }
    } catch (e) { out.errs.push('vue3:' + e.message); }
    try {                                   // Vue2 + vue-router3
      const vm = el.__vue__;
      const rt = vm && vm.$router;
      if (rt) {
        push((rt.options || {}).routes || [], 'vue2');
        if (out.routes.length) return out;
      }
    } catch (e) { out.errs.push('vue2:' + e.message); }
  }
  return out;
}
"""


def normalize(routes) -> list[dict]:
    """路由表 → 可逐页采集的静态页面清单（去动态段、去重、去父容器路由）。

    父容器路由（`/a/b` 与 `/a/b/c` 同时存在）没有独立页面内容，采它只会拿到
    子页或空白；判据是「有另一个路由以它 + / 开头」，属于结构判断。
    """
    items: list[dict] = []
    seen: set = set()
    for r in routes or []:
        if not isinstance(r, dict):
            continue
        path = str(r.get("path") or "").strip()
        if not path or path == "/" or path in seen:
            continue
        if ":" in path or "*" in path or _SKIP.search(path):
            continue                                  # 动态/通配/结构页
        if not path.startswith("/"):
            path = "/" + path
        seen.add(path)
        items.append({"path": path, "name": str(r.get("name") or ""),
                      "title": str(r.get("title") or "")})
    keep = []
    for it in items:
        prefix = it["path"] + "/"
        if any(o["path"].startswith(prefix) for o in items if o is not it):
            continue                                  # 是别人父级：没有独立内容
        keep.append(it)
    return keep


def fetch(sid: str, evaluate=None, sync=None, ids=None) -> dict:
    """在已导航到站内的会话里读路由表。返回 {source, routes, errs}。

    evaluate/sync/ids 由调用方注入（`recon_bsk` 的实现），本模块不直接依赖
    某个后端——以后换驱动不用改这里。
    """
    if not (evaluate and sync and ids):
        return {"source": "", "routes": [], "errs": ["缺少浏览器驱动"]}
    last = ""
    for _ in range(5):
        ctx, obs = ids(sync(sid))
        if not ctx:
            time.sleep(1.2)
            continue
        val, err = evaluate(sid, "(%s)()" % ROUTER_JS, ctx, obs)
        if isinstance(val, dict):
            return {"source": str(val.get("source") or ""),
                    "routes": val.get("routes") or [],
                    "errs": val.get("errs") or []}
        last = err or last
        time.sleep(1.2)
    return {"source": "", "routes": [], "errs": [last[:120]]}


def fetch_pw(page) -> dict:
    """playwright 驱动版路由读取：在已进站的 page 上执行 ROUTER_JS。

    与 fetch（BSK 注入版）同口径同返回形状；路由读不到就空手回来，
    调用方退回「按 paths 逐页」，绝不报错挡侦察。
    """
    try:
        val = page.evaluate("(%s)()" % ROUTER_JS)
    except Exception as e:                        # noqa: BLE001
        return {"source": "", "routes": [], "errs": [f"{type(e).__name__}: {e}"[:120]]}
    if not isinstance(val, dict):
        return {"source": "", "routes": [], "errs": ["路由表读取无返回"]}
    return {"source": str(val.get("source") or ""),
            "routes": val.get("routes") or [],
            "errs": val.get("errs") or []}


def out_file(project: str) -> str:
    return os.path.join("data", "kb", "selectors", project, "bsk_routes.json")


def save(project: str, base_url: str, routes: list[dict],
         source: str = "router") -> str:
    dest = out_file(project)
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    payload = {"source": source, "captured_at": time.strftime("%Y-%m-%d %H:%M:%S"),
               "base_url": str(base_url or "").rstrip("/"),
               "routes": [{"menu": r.get("title") or r.get("name") or "",
                           "path": r.get("path")} for r in routes]}
    with open(dest, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=1)
    return dest


def paths_of(project: str) -> list[str]:
    """读已落盘的路由清单（只回路径，供侦察按页跑）。没有文件回空列表。"""
    try:
        with open(out_file(project), encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return []
    return [str(r.get("path")) for r in data.get("routes") or []
            if str(r.get("path") or "").startswith("/")]
