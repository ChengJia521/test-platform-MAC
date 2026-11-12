"""BSK（BrowserSkill）侦察后端：借用户真实浏览器登录态做页面结构实采。

playwright 的死穴（SSO 弹跳 / 重登限流 / 隔离窗口里 SPA 白屏）在这里都不存在：
跑在用户真实浏览器里、登录态永续，`evaluate` 执行与 playwright 同一份采集脚本
（`recon_collect_js`），产出同形状映射表，下游零改动消费。零 token（CLI 驱动，
不调 LLM）；代价是依赖本机已登录的真实浏览器（CI / 无人值守不可用），只做后端之一。

前置：bsk CLI + daemon 常驻（宿主回收子进程时 `BSK_AUTO_START=0` 由外部拉起
`daemon start --foreground`）+ 扩展已连接。登录未完成走 `request-help` 交还给人
（验证码 / 改密这类只有人能做的环节），平台侧只等待轮询，绝不代填凭据。
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time

from core.ui import bsk_lifecycle as lc
from core.ui import recon_collect as rc
from core.ui import selectors

MAX_PAGES = 80          # 显式路由全采（旧值 8/40 会把 50+ 条路由表截断）
NAV_TIMEOUT = "60s"
LOGIN_WAIT_LOOPS = 36          # request-help 后最多等几分钟（每次 wait-ms 5s）
_COLLECT_IIFE = "(%s)(null)" % rc.COLLECT_JS   # 可直接 evaluate 的成品脚本
_PWD_PROBE = "(() => document.querySelectorAll('input[type=password]').length)()"


class _StubLoc:
    """build_table 只用 page 做角色复核计数；BSK 侧没有 playwright 对象，恒回 1。"""

    def count(self):
        return 1


class _StubPage:
    def get_by_role(self, *args, **kwargs):
        return _StubLoc()


def _bsk() -> str:
    path = shutil.which("bsk") or shutil.which("bsk.exe")
    if path:
        return path
    home = os.path.expanduser("~")
    for cand in (os.path.join(home, ".local", "bin", "bsk.exe"),
                 os.path.join(home, ".local", "bin", "bsk")):
        if os.path.isfile(cand):
            return cand
    return "bsk"


def _run(args: list[str], timeout: int = 120) -> subprocess.CompletedProcess:
    """跑一条 bsk 命令。env 每次显式带 BSK_HOME/BSK_AUTO_START（宿主回收子进程，
    不能依赖前一次 shell 导出）。"""
    env = dict(os.environ)
    env.setdefault("BSK_HOME", os.path.join(os.path.expanduser("~"), ".bsk"))
    env["BSK_AUTO_START"] = "0"
    return subprocess.run([_bsk(), *args], env=env, timeout=timeout,
                          capture_output=True, encoding="utf-8", errors="replace")


def _json_of(cp: subprocess.CompletedProcess) -> dict:
    """stdout → dict；失败返回 {error: …}，把 stderr 带回去。"""
    try:
        out = json.loads(cp.stdout or "{}")
        return out if isinstance(out, dict) else {"_raw": out}
    except Exception:                              # noqa: BLE001
        return {"error": (cp.stderr or cp.stdout or "").strip()[:400]}


def _nav(sid: str, url: str) -> dict:
    """导航。SPA 换文档后旧上下文失效，每次导航前先 sync 拿新 context/observation。

    页面持续自刷新（轮询/websocket 的监控页实测）时严格观察几乎必然过期，
    报 "The strict observation changed before this action" / permission_denied。
    对策：`--wait-until commit`（不等 load，窗口更窄）+ 内层快重试 3 次，
    实测第 2 次即成功。重试放在这里、不在调用方，所有导航点一起受益。
    """
    err = ""
    for _ in range(3):
        synced = _sync(sid)
        ctx, obs = _ids(synced)
        args = ["navigate", url, "--session", sid, "--wait-until", "load",
                "--timeout", NAV_TIMEOUT, "--json"]
        tid = lc.own_tab(sid)                  # 自开标签页：显式指定，避免打到空白活动标签
        if tid:
            args += ["--tab-id", tid]
        if ctx:
            args += ["--context", ctx]
        if obs:
            args += ["--observation", obs]
        out = _json_of(_run(args))
        if not (out.get("code") or out.get("error")):
            return out
        err = str(out.get("message") or out.get("error") or out.get("code"))[:200]
        time.sleep(0.2)
    return {"error": err}


def _sync(sid: str) -> dict:
    return _json_of(_run(["cooperate", "sync", "--session", sid, "--json"]))


def _ids(synced: dict) -> tuple[str, str]:
    """sync 回包 → (context_id, 顶层 observation_id)。顶层在前还是后不定，
    observation.observation_id 永远嵌在里面——直接按字段路径取。"""
    ctx = str(synced.get("context_id") or "")
    obs = str(synced.get("observation_id") or "")
    return ctx, obs


def _evaluate(sid: str, expr: str, ctx: str, obs: str):
    """返回 (值或 None, 报错串)。错误不吞——调用方重试并把最后一错带回证据。"""
    cp = _run(["evaluate", expr, "--session", sid, "--context", ctx,
               "--observation", obs, "--json"])
    out = _json_of(cp)
    if out.get("error"):
        return None, str(out["error"])[:160]
    for key in ("value", "result", "data"):
        val = out.get(key)
        # dict 也要认：探针脚本（读菜单/容器）回 JSON 对象，早先只认 list/int/str
        # 会被当「无返回」吞掉
        if isinstance(val, (list, dict, int, str)) and val != {}:
            return val, ""
    if isinstance(out.get("_raw"), list):
        return out["_raw"], ""
    m = re.search(r"\[.*\]", cp.stdout or "", re.S)
    if m:
        try:
            return json.loads(m.group(0)), ""
        except Exception:                          # noqa: BLE001
            pass
    return None, str(out.get("message") or cp.stdout or "")[:160]


def _wait_login(sid: str, ctx: str, obs: str, what: str) -> bool:
    """登录未完成：request-help 交还给人，轮询等密码框消失。True=已登录。"""
    _run(["request-help", "--session", sid, "--message",
          "请在弹出的浏览器窗口完成登录（%s），完成后我会继续采集" % what])
    for _ in range(LOGIN_WAIT_LOOPS):
        _run(["wait-ms", "5000", "--session", sid])
        ctx, obs = _ids(_sync(sid)) or (ctx, obs)
        if not ctx:
            continue
        n_pwd, _e = _evaluate(sid, _PWD_PROBE, ctx, obs)
        if n_pwd == 0:
            return True
    return False


def _carry_options(project: str, path: str, table: dict) -> int:
    """沿用上一轮已采的下拉枚举（默认不重采时的兜底，见调用处注释）。"""
    try:
        from core.ui import selector_map as sm
        prev = sm.entries_of(sm.read_json(sm.map_file(project, path)))
    except Exception:                              # noqa: BLE001
        return 0
    n = 0
    for k, v in (table or {}).items():
        old = prev.get(k) or {}
        opts = list(old.get("options") or [])
        if opts and not v.get("options"):
            v["options"] = opts
            n += len(opts)
    return n


def _prior_count(project: str, path: str) -> int:
    """上一轮该页采到的条目数（采集退化判据，读不到算 0 = 不做判断）。"""
    try:
        from core.ui import selector_map as sm
        return len(sm.entries_of(sm.read_json(sm.map_file(project, path))))
    except Exception:                          # noqa: BLE001
        return 0


def _too_few(new: int, prior: int) -> bool:
    """本次远少于上一轮（<1/3）且上一轮够大 → 判骨架快照（SPA 渐进渲染实测）。"""
    return prior >= 5 and new * 3 < prior


def _collect_page(sid: str, project: str, path: str, base: str,
                  dialogs: bool = False, options: bool = False) -> dict:
    """导航 → 同步 → evaluate 采集脚本 → 建表 → 截图 → 落盘。失败只带 error。"""
    try:
        return _collect_page_inner(sid, project, path, base, dialogs=dialogs,
                                   options=options)
    except Exception as e:                         # noqa: BLE001  单页异常不拦整轮
        return {"path": path, "url": base + path, "count": 0, "table": {},
                "error": "采集异常：%s: %s" % (type(e).__name__, str(e)[:100])}


def _collect_page_inner(sid: str, project: str, path: str, base: str,
                        dialogs: bool = False, options: bool = False,
                        retried: bool = False) -> dict:
    nav = _nav(sid, base + path)
    if nav.get("error"):
        return {"path": path, "url": base + path, "count": 0, "table": {},
                "error": "打不开：%s" % str(nav.get("error"))[:120]}
    time.sleep(1.0)                                # SPA 首屏缓冲；其余靠重试环自适应
    from core.ui import recon_bsk_tree as _tree
    _tree.expand(sid)                              # 树形/懒加载子节点先展开再采
    raw = None; ctx = obs = eval_err = ""; reloaded = False
    best: list | None = None
    prev_len = -1
    t_start = time.time()
    for _ in range(8):                             # sync→evaluate，空/被拦才退避重试
        ctx, obs = _ids(_sync(sid))
        if not ctx:
            if not reloaded:                       # 空标签自愈：重载一次再试
                reloaded = True
                _run(["reload", "--session", sid], timeout=60)
            time.sleep(0.5)
            continue
        got, eval_err = _evaluate(sid, _COLLECT_IIFE, ctx, obs)
        # SPA 渐进渲染：过早的快照只有骨架（实测 46 条的页面采成 1 条）。判据=
        # 条数与前一次一致（稳定）且 ≥5；虚拟滚动列表条数一直在变，用 5s 采样
        # 上限兜住，取最大的一份，绝不无限等。
        if isinstance(got, list):
            if best is None or len(got) > len(best):
                best = got
            if len(got) >= 5 and len(got) == prev_len:
                raw = got
                break
            prev_len = len(got)
        if best and time.time() - t_start > 5.0:
            break
        time.sleep(0.5)                            # 异步列表还在刷：退避后重试
    if raw is None and best:
        raw = best                                 # 页面确实元素少：用最大那份
    if not isinstance(raw, list) or not raw:
        return {"path": path, "url": base + path, "count": 0, "table": {},
                "error": "采集脚本无返回：%s" % (eval_err or "页面持续变化")[:120]}
    table, dropped, total = rc.build_table(_StubPage(), raw, project=project)
    # 采集退化保护：SPA 渐进渲染偶尔只给骨架（实测 46 条的页采成 1 条，且不覆盖
    # 就等于把上一轮的好数据冲掉）。判据=比上一轮少一个数量级 → 重进一次页面；
    # 仍退化则如实报错、**不落盘**，保留上一轮结果。页面真精简了：删掉该页 json 重跑。
    prior = _prior_count(project, path)
    if _too_few(len(table), prior):
        if not retried:
            time.sleep(2.0)
            return _collect_page_inner(sid, project, path, base, dialogs=dialogs,
                                       options=options, retried=True)
        return {"path": path, "url": base + path, "count": 0, "table": {},
                "error": "采集退化：本次 %d 条 vs 上一轮 %d 条（疑似骨架快照），"
                         "已保留上一轮结果" % (len(table), prior)}
    # 下拉枚举：逐字段点开下拉是本链路最重的动作（实测单页 30-195s，占整页
    # 耗时 80%）。枚举值几乎不随发布变化，所以默认不重采，直接沿用上一轮的
    # 结果（--options 显式重采）。这样常规侦察回到 ~8s/页。
    n_opt = 0
    if options:
        try:
            from core.ui import recon_bsk_options as _ro
            got = _ro.collect(sid)
            if got:
                n_opt = _ro.merge_into(table, got)
        except Exception:                          # noqa: BLE001
            n_opt = 0
    else:
        n_opt = _carry_options(project, path, table)
    # 正文快照便宜（1 次 evaluate，进证据闸）；开弹窗（snapshot+step）重操作，
    # dialogs=True 且页面有触发按钮才做，常规侦察只靠页面正文（~6s/页）
    from core.ui import recon_bsk_dialog as _dlg
    n_dlg = _dlg.collect_extras(sid, project, path,
                                may_dialog=dialogs and _dlg.has_trigger(table))
    shot, _html = selectors.artifacts(project, path, "")
    try:
        os.makedirs(os.path.dirname(shot), exist_ok=True)
        _run(["screenshot", "--session", sid, "--context", ctx,
              "--observation", obs, "--full-page", "--out", shot],
             timeout=180)
    except Exception:                              # noqa: BLE001  截图失败不拦采集
        shot = ""
    file = selectors.save_page(project, path, table, url=base + path)
    return {"path": path, "url": base + path, "count": len(table),
            "table": table, "raw": total, "dropped": len(dropped),
            "shot": shot if os.path.isfile(shot) else "", "file": file,
            "options": n_opt, "dialogs": n_dlg, "error": ""}


def _renew(sid: str, base: str) -> str:
    """换新会话并回站内首页，返回新 session_id。"""
    sid = lc.renew(_run, _json_of, sid)
    _nav(sid, base + "/")
    time.sleep(1.5)
    return sid


def recon(project: str, url: str, paths=None, user: str = "", pwd: str = "",
          headed: bool = False, force: bool = True, verbose: bool = False,
          dialogs: bool = False, options: bool = False, **_kw) -> dict:
    """跑一次 BSK 侦察。签名与 recon.recon 对齐，多余参数收进 **_kw 忽略。

    无缓存（登录态在用户浏览器里，重跑无成本）。单页浏览器侧错误 → 换会话重试；
    每 REFRESH_EVERY 页主动换会话（见 bsk_lifecycle）。
    """
    started = time.time()
    probe = _run(["status"])
    if probe.returncode != 0:
        return {"ok": False, "backend": "browser_skill",
                "error": "daemon 未运行：请先在独立终端执行 `bsk daemon start`，"
                         "并确认浏览器扩展已连接（bsk doctor 查看状态）"}
    base = (url or "").rstrip("/")
    if not base:                       # 没传 --url 时与环境档案同源（与 playwright 一致）
        try:
            from core.generator import env_profile as _ep
            base = str((_ep.load(project) or {}).get("base_url") or "").strip().rstrip("/")
        except Exception:                          # noqa: BLE001
            base = ""
    if not base:
        return {"ok": False, "backend": "browser_skill",
                "error": "没有被测地址：请在 env_profile.base_url 或 --url 填写测试地址"}
    sid = lc.new_session(_run, _json_of)
    if not sid:
        return {"ok": False, "backend": "browser_skill",
                "error": "会话启动失败"}
    # 准备标签页：同站点用户标签借用，没有就自己开（见 bsk_lifecycle）。
    borrowed = lc.borrow_user_tab(_run, _json_of, sid, base)
    for _ in range(5):                     # 等扩展挂上帧（新开/借入都要等）
        if _ids(_sync(sid))[0]:
            break
        time.sleep(1.5)
    if borrowed[0]:
        time.sleep(0.5)
    try:
        nav: dict = {}
        if borrowed[0]:                    # 借的标签页停在别的页面 → 导航过去
            for _ in range(3):             # strict observation 会被 SPA 刷新抢走→重试
                nav = _nav(sid, base)
                if not nav.get("error"):
                    break
        if nav.get("error"): return {"ok": False, "backend": "browser_skill", "login": "error",
                                     "error": "打不开被测地址：%s" % str(nav.get("error"))[:120]}
        time.sleep(1.5)                    # 自开标签页已在 base，跳过首次导航（实测
                                           # 新标签立刻 navigate 会报 no observable document）
        ctx = obs = ""
        for _ in range(3):                     # SPA 刷新会吃掉观察：sync 重试
            ctx, obs = _ids(_sync(sid))
            if ctx:
                break
        # 登录误判闸：sync 拿不到上下文 ≠ 要登录（默认不等）；/register 等
        # 公开页自带密码框也不等（看 pathname，零项目词）
        n_pwd = here = ""
        if ctx:
            n_pwd, _e = _evaluate(sid, _PWD_PROBE, ctx, obs)
            here, _e = _evaluate(sid, "location.pathname", ctx, obs)
        _need = (str(n_pwd).isdigit() and int(n_pwd or 0) > 0
                 and not re.search(r"register|signup|sign-up", str(here)))
        if _need and not _wait_login(sid, ctx, obs, base):
            return {"ok": False, "backend": "browser_skill", "login": "failed",
                    "error": "登录未完成（等待人工操作超时）"}
        pages: list[dict] = []
        seen: set[str] = set()
        queue = [p if str(p).startswith("/") else "/" + str(p) for p in (paths or ["/"])]

        def _swap() -> None:
            # 换会话：借的标签页先还原再借回（Agent Window 随会话一起关）
            nonlocal sid, borrowed
            if borrowed[0]:
                lc.restore_tab(_run, sid, *borrowed)
                borrowed = ("", "")
            sid = _renew(sid, base)
            nb = lc.borrow_user_tab(_run, _json_of, sid, base)
            if nb[0]:
                borrowed = nb

        for i, path in enumerate(queue[:MAX_PAGES]):
            if path in seen:
                continue
            seen.add(path)
            if i and i % lc.REFRESH_EVERY == 0:       # 主动换会话，防累积性卡死
                _swap()
            got = _collect_page(sid, project, path, base, dialogs=dialogs,
                                options=options)
            if got.get("error") and lc.is_dead(got["error"]):
                _swap()                               # 换新会话重试一次
                again = _collect_page(sid, project, path, base)
                got = again if not again.get("error") else got
            pages.append(got)
            if verbose:
                print("  %-46s %s" % (path, got.get("error")
                                      or "%d 条 / 枚举 %s" % (got.get("count"),
                                                              got.get("options"))))
        ok_pages = [p for p in pages if not p.get("error")]
        return {"ok": bool(ok_pages),
                "error": "" if ok_pages else "没有采集到任何页面",
                "backend": "browser_skill", "login": "bsk", "project": project,
                "pages": pages, "entries": sum(p["count"] for p in ok_pages),
                "map_files": [p["file"] for p in ok_pages if p.get("file")],
                "elapsed": round(time.time() - started, 1)}
    finally:
        if borrowed[0]:
            lc.restore_tab(_run, sid, *borrowed)   # 先还原用户页面再关会话
        lc.stop_session(_run, sid)
