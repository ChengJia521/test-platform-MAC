"""统一侦察调度：深浅开关 + 缓存优先（平台侧零 token 的离线复用）。

两个后端，产物都落在同一套 selector_map / selector_registry，下游生成器零改动消费：
- playwright（默认，零 token）：core/ui/recon.py，本身带缓存，force=False 不登录、不启浏览器。
- ego（离线摄入，零 token）：core/ui/ego_bridge.py，消费 agent 侧 ego-browser 脚本已产出的
  artifact JSON；未摄入时如实提示先跑 ego 脚本。ego 的 token 消耗只在「产出 artifact」
  那一步（agent 侧 node 脚本），平台侧摄入是幂等合并、持久化后不重跑。

设计原则（铁律：可复用 / 可拓展，开发期总优先）：
- 零业务词、零项目名硬编码；后端名来自配置 / 参数，差异只在选择，不写死。
- 单文件 ≤300 行；只做「调度 + 缓存优先 + 开关」，不实现任何浏览器逻辑（复用既有）。
"""

from __future__ import annotations

import os

from core.ui import recon as _recon
from core.ui import selectors as _sel
from core.ui import ego_bridge as _ego


def _backend_choice(backend: str | None) -> str:
    """解析后端名：参数 > 环境变量 RECON_BACKEND > 默认 playwright。"""
    b = (backend or os.environ.get("RECON_BACKEND") or "playwright").strip().lower()
    return b if b in ("playwright", "ego", "auto", "browser_skill") else "playwright"


def _ego_ready(project: str) -> bool:
    """ego 产物是否已摄入（菜单树落盘即视为已采集，selector_map 也已 ready）。"""
    try:
        from core.ui import selector_registry as _reg
        d = os.path.join(os.getcwd(), "data", "kb", "selectors",
                         _reg.safe_project(project)
                         if hasattr(_reg, "safe_project") else project)
        if os.path.isfile(os.path.join(d, "ego_menu_tree.json")):
            return True
    except Exception:  # noqa: BLE001  目录/模块异常不应阻断调度
        pass
    return bool(_sel.summary(project).get("ready"))


def dispatch(project: str, *, backend: str | None = None, force: bool = False,
             url: str = "", paths=None, user: str = "", pwd: str = "",
             **kwargs) -> dict:
    """统一侦察入口。返回与 recon.recon 同形状的结果，下游无感。

    backend=playwright（默认）：跑 recon.recon，其自带缓存（force=False 不重跑）。
    backend=ego：复用已摄入的 ego 产物（零 token）；未摄入如实提示。
    backend=auto：**真实浏览器会话优先**（学 ego：根本不登录，天然免疫 SSO/验证码/
    限流）→ daemon 不在再看 ego 产物 → 最后才是 playwright 自动登录（CI 场景）。

    token_cost 字段明示本次是否消耗 token：cached=零 token 复用；browser=跑了浏览器；
    n/a=需要 agent 侧先跑 ego 脚本（那一步才烧 token）。
    """
    b = _backend_choice(backend)
    if b == "auto":
        # 学 ego（2026-11-12 定调）：真实浏览器会话优先，零登录、零项目词；
        # daemon 未运行时 recon_bsk 廉价返回 ok=False，自动降级，无需额外探测。
        from core.ui import recon_bsk
        fb = recon_bsk.recon(project, url=url, paths=paths, user=user, pwd=pwd,
                             force=force, **kwargs)
        if fb.get("ok"):
            fb["backend"] = "browser_skill"
            fb["token_cost"] = "browser"
            return fb
        b = "ego" if _ego_ready(project) else "playwright"

    if b == "browser_skill":
        # BSK 兜底通道（2026-11-11）：复用用户真实浏览器登录态，零 LLM token；
        # 适用于 playwright 登录失败 / 自定义控件采不到的场景。CI 不可用。
        from core.ui import recon_bsk
        res = recon_bsk.recon(project, url=url, paths=paths,
                              user=user, pwd=pwd, force=force, **kwargs)
        res.setdefault("backend", "browser_skill")
        res["token_cost"] = "browser"
        return res

    if b == "ego":
        if _ego_ready(project):
            res = _ego.build_recon_result(project)
            res["backend"] = "ego"
            res["token_cost"] = "cached"
            return res
        return {"ok": False, "backend": "ego", "token_cost": "n/a",
                "error": "ego 产物尚未摄入",
                "hint": ("先执行 ego-browser 脚本产出 artifact.json，再运行 "
                         "`python scripts/recon_ego.py --project %s --artifact <json>` 摄入"
                         % project)}

    # 默认 playwright（零 token + 自带缓存）
    res = _recon.recon(project, url=url, paths=paths, user=user, pwd=pwd,
                       force=force, **kwargs)
    res["backend"] = "playwright"
    res["token_cost"] = "cached" if res.get("cached") else "browser"
    # 自动兜底（2026-11-12，对应「任何项目任何测试环境都能侦察到位」）：
    # playwright 必须模拟登录，遇到 SSO 重定向 / 重登限流 / 验证码 等场景会落不了地；
    # 这时复用用户真实浏览器会话（browser_skill，与 ego 同原理、零登录）继续侦察。
    # 逻辑零项目词——是否兜底只看 playwright 有没有拿到页面，BSK 是否可用由它自己判断。
    if not res.get("ok") or not res.get("pages"):
        try:
            from core.ui import recon_bsk
            fb = recon_bsk.recon(project, url=url, paths=paths,
                                 user=user, pwd=pwd, force=force, **kwargs)
            if fb.get("ok"):
                fb["backend"] = "browser_skill(fallback)"
                fb["token_cost"] = "browser"
                fb["fallback_from"] = "playwright:%s" % (
                    res.get("login") or res.get("error") or "no-pages")
                return fb
        except Exception:                      # BSK 不可用（未装/未连）：不动原结果
            pass
    return res
