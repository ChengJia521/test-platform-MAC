"""agent 补洞探针：剧本探针盲区（悬停提示/弹窗文案/行操作）由 LLM 出动作清单去采。

为什么存在（2026-11-15 对齐）：`state_probe` 的剧本只覆盖「填表→查询」5 类，
tooltip、详情弹窗、行按钮之后的文案它永远不触发。这些文案人工在环境上点一遍
就有——所以让 LLM 替人点这一遍。**LLM 每页只调 1 次**（Stagehand 的经济账：
首次出计划，产出入 `state_facts` 落库，之后生成期读库零成本；重扫由签名门控
决定要不要再来）。

安全红线（信任边界，不因 LLM 而放宽）：
- 动作清单先过一遍硬过滤再执行：目标名必须**精确命中本轮页面实采元素**
  （模型幻觉出的名字直接丢），动作只允许 hover / click；
- 名字含提交类词（删除/保存/确认/导入/上传/导出/提交/重置…，与 `state_probe`
  同源黑名单）的目标无条件拒绝——开弹窗可以，落库动作不行；
- 每次 click 之后按 Escape 收浮层，页面状态不许跨动作泄漏；
- 每页动作数上限 `MAX_ACTIONS`，整轮预算 `MAX_PAGES`：补洞是增益，不是重扫。

产出形状与剧本探针一致（{name, action, added, shot, error}），`state_facts.save`
与断言层不用改一行。`name` 前缀 `agent:` 供账本与人话展示区分来源。
"""

from __future__ import annotations

import json
import re
import time

from core.ui import state_facts
from core.ui.state_probe import _FORBIDDEN, _shot, _stable_texts, _texts

MAX_ACTIONS = 6         # 单页最多执行几步（LLM 给多了截断，控时长）
MAX_PAGES = 30          # 单轮最多过几页（控 token：每页 1 次调用）
MAX_PHRASES = 40        # 喂给模型的待补文案上限（超了下轮再补）

# 操作反馈不是「页面文案」：开合按钮自身文字会随点击翻转（真机「更多筛选条件 展开条件」
# 点完变「收起条件」），加载态也不算证据（真机「查询中...」被当成一条文案入库）。
# 只按形态判，不认项目词——任何项目的开合控件都是这个规律。
# 待补清单的粒度：账本存的是**整句预期**（「101 个字符被拒绝：该长度无法提交。」），
# 而页面上真实存在的是其中引号内那截原子文案（「导出任务已提交…」）。直接拿整句
# 去页面上找永远对不上（2026-11-15 实测：模型对整句完全无从下手）。
_QUOTED = re.compile(r'["「]([^"」]{2,40})["」]')
# 这些是**用例在描述页面行为**，不是页面上的字（「页面重新加载，列表仍展示…」
# 永远不会以这整句出现在 DOM 里）。含这些词且无引号的整句一律不进待补清单——
# 塞给模型只会让它一头雾水（2026-11-15 实测：24 条里一半是这种）。
_DESCRIPTIVE = re.compile(r"页面|列表|输入框|分页|弹窗|详情|重新|展示|显示为|结果中|字段")
_UI_FEEDBACK = re.compile(
    r"^(展开|收起|加载中|查询中|请稍候|正在(查询|加载|渲染))[^，。；]{0,6}[.…。]*$")

# 悬停候选：title/aria-describedby 挂着的说明文本（CSS tooltip 挂载前不在 DOM）
_HOVER_JS = """() => Array.from(document.querySelectorAll('[title],[aria-describedby]'))
  .filter(e => e.getClientRects().length)
  .slice(0, 60)
  .map(e => ({text: String((e.innerText || e.value || e.getAttribute('aria-label') || '')).trim().slice(0, 40),
              tip: String(e.getAttribute('title') || '').trim().slice(0, 60)}))"""

# 点击候选：可点且可见的按钮/链接/页签/菜单项（与 recon 采集同口径的轻量版）
_CLICK_JS = """() => Array.from(document.querySelectorAll(
    'button,a,[role=button],[role=tab],[role=menuitem],.el-button,.el-menu-item'))
  .filter(e => e.getClientRects().length && !e.disabled)
  .map(e => String((e.innerText || '').trim()).replace(/\\s+/g, ' ').slice(0, 40))
  .filter(t => t && t.length >= 2 && t.length <= 24)"""

_SYSTEM = (
    "你在替测试工程师采集一个 Web 页面的动态文案证据——那些只有操作之后才出现的字"
    "（校验提示、悬停说明、弹窗里的字段名与状态）。给你：页面有哪些区域、待补的文案、"
    "可点元素、可悬停元素。\n"
    "规则：\n"
    "1) 按「这个动作之后，哪种文案最可能出现」来配对：点查询/筛选可能出校验与空态，"
    "悬停指标/字段可能出 tooltip，点详情/查看可能带出弹窗字段；\n"
    "2) 同一目标只出一次，不要把一个按钮重复押给多条文案；\n"
    "3) target 必须一字不差来自清单，不许发明；\n"
    "4) 挑最有把握的 1–3 个动作即可，全无可能才输出 []；\n"
    "5) 只输出 JSON 数组，每项 {\"phrase\":\"待补文案原文\",\"action\":\"hover|click\","
    "\"target\":\"元素名\",\"why\":\"一句话\"}。"
)


def _call_llm(prompt: str) -> list[dict]:
    """单次调用（system+user），失败返回 []——补洞是增益，不抛。"""
    from core import model_config
    from core.generator.case_generator import chat
    body, _ = chat(model_config.agent_model(), (_SYSTEM, prompt), max_tokens=2000)
    raw = ((body.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
    if "_err" in body:
        return []
    try:
        data = json.loads(re.search(r"\[[\s\S]*\]", raw).group(0)) if "[" in raw else []
    except Exception:                              # noqa: BLE001
        return []
    return data if isinstance(data, list) else []


def _atoms(text: str) -> list[str]:
    """整句预期 → 可落地的原子文案。

    规则：有引号就抽引号内的（那才是页面原话）；没引号时，只有**不像在描述页面
    行为**的短句才保留（「导出任务已提交…」是提示，「页面重新加载，列表仍展示…」
    是描述，后者永远不会以原句出现在 DOM 里）。
    """
    raw = str(text or "").strip()
    got = [x.strip() for x in _QUOTED.findall(raw) if x.strip()]
    if got:
        return got
    return [] if _DESCRIPTIVE.search(raw) else ([raw] if raw else [])


def pending_phrases(project: str, limit: int = MAX_PHRASES) -> list[str]:
    """待补清单：账本里「转不出断言、且理由是页面文案没见过」的那些预期原文。

    两个来源都要看，缺一不可（2026-11-15 实测踩到）：
    - `rows` 里 evidence 标了 `text_unverified#`——生成脚本时判定「页面上找不到」；
    - `skipped` 里理由是「RAG 无命中 / 页面无文案 / 需人工确认页面文案」——
      补断言阶段就发现页面没给过这些字，**比 text_unverified 更常见**（实测某项目
      31 条 skipped 里 23 条属这类）。只认前者会让补洞永远没活干。

    已在事实库/静态快照里见过的文案不算待补——那已经采到了，缺的是断言而不是证据。
    """
    from core.ui import assertion_cache
    from core.ui import page_evidence
    data = assertion_cache.load(project)
    out: list[str] = []

    def _want(phrase: str) -> bool:
        p = str(phrase or "").strip()
        if not p or not state_facts.keep(p) or p in out:
            return False
        if state_facts.has(p, project):
            return False                           # 动态文案库已有
        try:
            if page_evidence.has(p, project):
                return False                       # 静态快照/证据链已有
        except Exception:                          # noqa: BLE001  证据层不可用不算命中
            pass
        return True

    for row in (data.get("rows") or {}).values():
        ev = str((row or {}).get("evidence") or "")
        if ev.startswith("text_unverified#"):
            for atom in _atoms(ev[len("text_unverified#"):]):
                if _want(atom):
                    out.append(atom)
                    if len(out) >= limit:
                        return out
    # skipped：理由里点名「页面文案」的才捞，别的（格式/结构/需人工看图）补洞也救不了
    for text, info in (data.get("skipped") or {}).items():
        reason = str((info or {}).get("reason") if isinstance(info, dict) else info or "")
        if not any(k in reason for k in ("RAG", "页面文案", "页面无", "需人工确认页面")):
            continue
        for atom in _atoms(text):
            if _want(atom):
                out.append(atom)
                if len(out) >= limit:
                    return out
    return out


def page_hint(page) -> str:
    """页面区域的一句话概括（喂模型的场景线索）。

    只按元素构成推断，不认项目词：有 input 就当有筛选/表单，有表格就当有列表，
    有角色 button 多就当操作密集。猜错也只是少一条线索，不影响过滤。
    """
    n = {}
    for tag, sel in (("input", "input,textarea,select"),
                     ("table", "table,[role=table],[role=grid]"),
                     ("tab", "[role=tab]"),
                     ("img", "img,canvas")):
        try:
            n[tag] = page.locator(sel).count()
        except Exception:                          # noqa: BLE001
            n[tag] = 0
    bits = []
    if n["input"] >= 3:
        bits.append("有筛选/表单区（%d 个输入）" % n["input"])
    if n["table"]:
        bits.append("有列表/表格")
    if n["tab"]:
        bits.append("有页签（切页签可能藏着不同文案）")
    if n["img"]:
        bits.append("有图表/图片区域")
    return "；".join(bits) or "普通页面"


def candidates(page) -> tuple[list[str], list[str]]:
    """本轮页面实采的 (可点元素名, 可悬停元素名)——模型只能在里面选。"""
    try:
        names = [str(t) for t in (page.evaluate(_CLICK_JS) or [])]
    except Exception:                              # noqa: BLE001
        names = []
    tips = []
    try:
        for e in page.evaluate(_HOVER_JS) or []:
            for v in (e.get("text"), e.get("tip")):
                if v and len(str(v).strip()) >= 2:
                    tips.append(str(v).strip())
    except Exception:                              # noqa: BLE001
        pass
    return names, sorted(set(tips))[:MAX_ACTIONS * 3]


def filter_plan(plan, clicks: list[str], hovers: list[str],
                phrases: list[str]) -> list[dict]:
    """硬过滤（信任边界）：动作合法 + 目标实采 + 非提交词 + 文案在待补清单。

    同一目标只保留第一条：真机 2026-11-15 模型对 5 条文案全押「点查询」，
    不去重就是同一个按钮连点 5 次（第 2 次起页面已变，采到的是操作反馈）。
    """
    ok_click, ok_hover, want = set(clicks), set(hovers), set(phrases)
    out: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for step in plan or []:
        if not isinstance(step, dict):
            continue
        act, tgt, ph = str(step.get("action") or ""), str(step.get("target") or ""), \
            str(step.get("phrase") or "").strip()
        if act == "click" and tgt in ok_click and not _FORBIDDEN.search(tgt):
            pass
        elif act == "hover" and tgt in ok_hover:
            pass
        else:
            continue                               # 幻觉目标/越权动作/提交词，丢
        if (act, tgt) in seen:
            continue                               # 同一动作同一目标只做一次
        seen.add((act, tgt))
        if ph and ph not in want:
            step = dict(step, phrase="")           # 文案对不上清单：仍执行但别冒领
        out.append(step)
        if len(out) >= MAX_ACTIONS:
            break
    return out


def _do_step(page, step: dict, before: set[str]) -> tuple[dict, set[str]]:
    """执行一步：动作 → 等稳定取文本 → diff → 关浮层。返回 (结果行, 步后基线)。

    基线必须由本函数返回：弹窗文案要「开着时」采，而基线必须是「关掉后」的现场。
    调用方若自己重取，会拿关窗后的文本当基线，下一步再点开同一弹窗时同一批文案
    会**重复算成新增**（真机 2026-11-15 实测：连点三次「新增」各采同样 6 条）。

    文本用 `_stable_texts` 等稳定：查询是异步的，抓早了只会拿到「查询中...」中间态。
    操作反馈词（展开/收起/加载中）不入库。
    """
    act, tgt = step["action"], step["target"]
    err, added = "", []
    try:
        loc = page.get_by_text(tgt, exact=True).first
        if act == "hover":
            loc.hover(timeout=3000)
        else:
            try:
                loc.click(timeout=4000)
            except Exception:                      # noqa: BLE001  按角色再点一次
                page.get_by_role("button", name=tgt).first.click(timeout=4000)
        after = _stable_texts(page)                # 浮层开着时取，才采得到里面的字
        added = sorted({t for t in after
                        if state_facts.keep(t) and not _UI_FEEDBACK.match(t)} - before)
        # 基线必须是「累计已见」而不是「此刻可见」：弹窗关掉后其文案离开 DOM，
        # 用可见文本当基线会让下一步重开同一弹窗再算一遍新增（真机连点三次「新增」
        # 各采 6 条）。累计集只增不减，才等价于「这条文案我已经采过了」。
        before = before | after
    except Exception as e:                         # noqa: BLE001  点不到/页面跳走
        err = "%s: %s" % (type(e).__name__, str(e)[:80])
    try:
        page.keyboard.press("Escape")              # 弹窗/下拉不许跨动作留着
        page.wait_for_timeout(200)
    except Exception:                              # noqa: BLE001
        pass
    return ({"name": "agent:%s:%s" % (act, tgt),
             "action": "%s「%s」%s" % ("悬停" if act == "hover" else "点开",
                                       tgt, step.get("why") or ""),
             "added": added, "shot": "", "error": err}, before)


def probe_page_agent(page, project: str, path: str, phrases: list[str]) -> dict:
    """一页的补洞：实采候选 → 1 次 LLM → 过滤执行 → 入事实库。返回 {ran, hits}。"""
    clicks, hovers = candidates(page)
    if not (clicks or hovers):
        return {"ran": 0, "hits": [], "note": "页面上没有可采的候选元素"}
    prompt = ("页面区域：%s\n待补文案：%s\n可点元素：%s\n可悬停元素：%s"
              % (page_hint(page), json.dumps(phrases, ensure_ascii=False),
                 json.dumps(clicks[:120], ensure_ascii=False),
                 json.dumps(hovers[:60], ensure_ascii=False)))
    steps = filter_plan(_call_llm(prompt), clicks, hovers, phrases)
    if not steps:
        return {"ran": 0, "hits": [], "note": "模型认为这些文案不在本页"}
    saved: list[dict] = []
    hits: list[str] = []
    before = _stable_texts(page)                   # 基线也要等稳定，否则逐步抖动
    for step in steps:
        row, before = _do_step(page, step, before)  # 基线由 _do_step 交回（关窗后）
        if row["added"]:
            row["shot"] = _shot(page, project, path, row["name"])
            saved.append(row)
            pool = " ".join(row["added"])
            hits += [ph for ph in (step.get("phrase"),) if ph and ph in pool]
    if saved:
        state_facts.save(project, path, saved, url=page.url or "")
    return {"ran": len(steps), "saved": len(saved),
            "hits": sorted(set(hits)), "note": ""}


def run(project: str, url: str, user: str = "", pwd: str = "",
        headed: bool = False) -> dict:
    """跑一轮补洞（独立浏览器会话，登录复用侦察引擎）。绝不抛，返回 ok+人话。"""
    from core.ui import recon as engine
    from core.ui import recon_collect as rc
    from core.ui import selectors
    from core.ui.recon_env import _env_profile
    phrases = pending_phrases(project)
    if not phrases:
        return {"ok": True, "skipped": "没有待补文案（账本里没有缺页面文案的条目）",
                "pages": [], "hits": []}
    # 登录入口与账号优先取项目配置：根地址未登录可能只渲染空壳（不跳 /login），
    # 拿它当登录页会「登录成功但页面是空的」（2026-11-15 实测，环境配置里已写明）。
    cfg = _env_profile(project) or {}
    login_url = str(((cfg.get("login") or {}).get("url")) or "").strip() or url
    acc = (cfg.get("accounts") or [{}])[0] if cfg.get("accounts") else {}
    user = str(user or acc.get("user") or acc.get("username") or "")
    pwd = str(pwd or acc.get("password") or "")
    started = time.time()
    pages_out, all_hits = [], list(phrases)
    try:
        from playwright.sync_api import sync_playwright
    except Exception as e:                          # noqa: BLE001
        return {"ok": False, "error": f"未安装 playwright（{e}）"}
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=not headed)
            try:
                ctx = browser.new_context(viewport={"width": 1440, "height": 900},
                                          ignore_https_errors=True)
                page = ctx.new_page()
                page.set_default_timeout(15000)
                ns = engine._login_ns(url, user, pwd)
                ns["_goto"](page, login_url)
                if ns.get("_pwd_visible") and ns["_pwd_visible"](page):
                    return {"ok": False, "error": "停在登录页：账号未通过或需人工验证"}
                from core.ui.recon_scan import settle
                for item in selectors.pages(project)[:MAX_PAGES]:
                    if not all_hits:
                        break
                    path = item["page"]
                    try:
                        ns["_goto"](page, rc.abs_url(url, path))
                        settle(page)
                    except Exception:               # noqa: BLE001  这页进不去就下一张
                        continue
                    res = probe_page_agent(page, project, path, all_hits)
                    all_hits = [ph for ph in all_hits if ph not in set(res.get("hits") or [])]
                    pages_out.append({"path": path, **res})
            finally:
                browser.close()
    except Exception as e:                          # noqa: BLE001
        return {"ok": False, "error": f"补洞中断：{type(e).__name__}: {e}",
                "pages": pages_out, "hits_remaining": all_hits}
    got = len(phrases) - len(all_hits)
    return {"ok": True, "project": project, "elapsed": round(time.time() - started, 1),
            "pages": pages_out, "wanted": len(phrases), "found": got,
            "hits_remaining": all_hits,
            "error": "" if got else "本轮没有补到任何文案（可能都不在这些页面上）"}
