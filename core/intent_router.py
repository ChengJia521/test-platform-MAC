"""意图路由：一句话先判「该走哪条执行路径」，再决定交给哪个 Agent。

为什么要有这一层：平台有三个入口（用例生成 / UI 自动化 / 侦察），但用户不会
按入口说话——他会说「帮我跑一下这批 UI 用例」「这份需求出测试用例」。没这一层，
两个 Agent 就会互相接错活：case_agent 收到「跑 UI 用例」会去生成用例，
web_agent 收到「出测试用例」会去改脚本。

判定方式（确定性优先，不烧模型）：
- 每个意图一组关键词，长词（≥4 字）权重 2（「生成测试用例」比「用例」更能定性）；
- 得分最高者胜，平票看 `priority`；
- 置信度 = 最高分 / 总分，低于 `min_confidence`（默认 0.5）就当没判出来（chat）。

配置分三层，后者覆盖前者：
1. 本文件 `DEFAULT_ROUTES`（离线可跑，不依赖任何文件）；
2. `data/intent_routes.json`（全局，多个项目共用）；
3. `data/projects/<项目>/data/intent_routes.json`（项目专属词）。
覆盖语义是「按 intent 追加关键词 + 覆盖同名字段」，不是整表替换——
否则项目想加两个词就得把整张表抄一遍，抄漏一个就静默降级。

`gate(agent, text)` 是给 Agent 入口用的：只有「明确属于**另一个** Agent 且
置信度够」才返回 redirect，其余（含判不出来）一律返回 None 表示放行。
宁可放行让人看错一次，也不要误拦把活推走。
"""

from __future__ import annotations

import json
import os
import re

# ---------------------------------------------------------------- 内置路由表
# agent 为空 = 不归任何 Agent（报告/缺陷这类是平台的页面功能）。
DEFAULT_ROUTES: tuple[dict, ...] = (
    {"intent": "ui_automation", "label": "UI 自动化", "path": "ui_exec",
     "agent": "web_agent", "priority": 5,
     "keywords": ["ui自动化", "ui 自动化", "web自动化", "自动化脚本", "生成脚本",
                  "执行用例", "跑用例", "跑一遍", "复跑", "重跑用例", "脚本执行",
                  "ui用例", "用例转脚本", "playwright", "定位器", "selector",
                  "pytest 脚本", "失败修复", "修脚本"]},
    {"intent": "case_generation", "label": "用例生成", "path": "case_gen",
     "agent": "case_agent", "priority": 5,
     "keywords": ["生成用例", "测试用例", "用例生成", "用例设计", "补充用例",
                  "用例评审", "需求文档", "prd", "测试点", "覆盖度", "质量门",
                  "评审意见", "打回"]},
    {"intent": "recon", "label": "页面侦察", "path": "recon", "agent": "web_agent",
     "priority": 4,
     "keywords": ["侦察", "扫描页面", "扫描一遍", "选择器", "映射表", "采集元素",
                  "元素清单", "selector 表", "补映射"]},
    {"intent": "defect", "label": "缺陷闭环", "path": "defect", "agent": "",
     "priority": 3,
     "keywords": ["缺陷", "提bug", "提 bug", "提单", "推送缺陷", "归因", "webhook",
                  "报缺陷", "缺陷单"]},
    {"intent": "report", "label": "报告与统计", "path": "report", "agent": "",
     "priority": 3,
     "keywords": ["报告", "通过率", "统计", "allure", "汇总", "结果分析",
                  "失败率", "覆盖率报告"]},
)

FALLBACK = {"intent": "chat", "label": "闲聊/未分类", "path": "chat", "agent": "",
            "priority": 0, "keywords": []}

# 长词更能定性：「生成测试用例」命中比「用例」命中值钱。
_LONG_WORD = 4
DEFAULT_MIN_CONF = 0.5


def _root() -> str:
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _norm(text: str) -> str:
    """匹配用归一化：全角转半角 + 小写 + 折叠空白。

    用户输入里「ＵＩ自动化」「UI  自动化」都要能命中同一组词。
    """
    out = []
    for ch in str(text or ""):
        code = ord(ch)
        if 0xFF01 <= code <= 0xFF5E:            # 全角 ASCII
            ch = chr(code - 0xFEE0)
        elif code == 0x3000:                    # 全角空格
            ch = " "
        out.append(ch)
    return re.sub(r"\s+", " ", "".join(out).lower()).strip()


def _read_json(path: str) -> dict:
    if not os.path.isfile(path):
        return {}
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except Exception:                          # noqa: BLE001
        return {}
    return data if isinstance(data, dict) else {}


def config_paths(project: str = "") -> list[str]:
    """全局 → 项目，后者覆盖前者（项目级走 config/ 优先，遗留 data/ 兜底）。"""
    paths = [os.path.join(_root(), "data", "intent_routes.json")]
    if project:
        try:
            from core import project_config as _pc
            got = _pc.path(project, "intent_routes.json", scope="project")
            if got:
                paths.append(got)
                return paths
        except Exception:                      # noqa: BLE001
            pass
        from core import project_config
        paths.append(os.path.join(project_config.project_dir(project), "data",
                                  "intent_routes.json"))
        # 测试/离线场景会把 _root() 指到临时目录，项目配置应随之落在其下
        for rel in (("config", "intent_routes.json"), ("data", "intent_routes.json")):
            alt = os.path.join(_root(), "data", "projects", project, *rel)
            if alt not in paths:
                paths.append(alt)
    return paths


def _merge(routes: list[dict], extra: dict) -> list[dict]:
    """按 intent 合并：追加关键词 + 覆盖字段（新增 intent 就 append）。"""
    by_intent = {r["intent"]: dict(r) for r in routes}
    order = [r["intent"] for r in routes]
    for raw in extra.get("routes") or []:
        if not isinstance(raw, dict) or not raw.get("intent"):
            continue
        name = str(raw["intent"])
        cur = by_intent.get(name)
        if cur is None:
            cur = {"intent": name, "label": name, "path": name, "agent": "",
                   "priority": 1, "keywords": []}
            order.append(name)
        kws = list(cur.get("keywords") or [])
        for kw in raw.get("keywords") or []:
            k = _norm(kw)
            if k and k not in kws:
                kws.append(k)
        cur["keywords"] = kws
        for key in ("label", "path", "agent", "priority"):
            if raw.get(key) is not None:
                cur[key] = raw[key]
        by_intent[name] = cur
    return [by_intent[n] for n in order]


def load_routes(project: str = "") -> tuple[list[dict], float, list[str]]:
    """返回 (routes, min_confidence, 生效的配置文件列表)。

    内置表先做归一化，保证和外部配置比较时口径一致（配置里写 "UI自动化"
    也要能跟内置的 "ui自动化" 对上）。
    """
    routes = [{**r, "keywords": [_norm(k) for k in r.get("keywords") or []]}
              for r in DEFAULT_ROUTES]
    conf, used = DEFAULT_MIN_CONF, []
    for p in config_paths(project):
        data = _read_json(p)
        if not data:
            continue
        used.append(p)
        if data.get("routes"):
            routes = _merge(routes, data)
        if isinstance(data.get("min_confidence"), (int, float)):
            conf = float(data["min_confidence"])
    return routes, conf, used


def _score(rules: list[dict], text: str) -> tuple[dict, dict]:
    """{intent: 分数} 与 {intent: [命中词]}。长词权重 2。

    同时拿「去空格变体」比一次：中文里用户随手打的空格（「UI 用例」/「UI用例」）
    不该改变判定结果，否则同一个说法有时命中有时不命中。
    """
    bodies = [text, text.replace(" ", "")]
    scores: dict[str, int] = {}
    hits: dict[str, list[str]] = {}
    for r in rules:
        got, total = [], 0
        for kw in r.get("keywords") or []:
            if kw and any(kw in b for b in bodies):
                got.append(kw)
                total += 2 if len(kw) >= _LONG_WORD else 1
        if total:
            scores[r["intent"]] = total
            hits[r["intent"]] = got
    return scores, hits


def route(text: str, project: str = "", routes: list[dict] | None = None,
          min_confidence: float | None = None) -> dict:
    """一句话 → {intent, label, path, agent, confidence, scores, hits, reason}。"""
    if routes is None or min_confidence is None:
        loaded, loaded_conf, _used = load_routes(project)
        rules = loaded if routes is None else routes
        conf_min = loaded_conf if min_confidence is None else float(min_confidence)
    else:
        rules, conf_min = routes, float(min_confidence)
    body = _norm(text)
    out = {"intent": FALLBACK["intent"], "label": FALLBACK["label"],
           "path": FALLBACK["path"], "agent": FALLBACK["agent"],
           "confidence": 0.0, "scores": {}, "hits": {}, "reason": "无关键词命中"}
    if not body:
        return out
    scores, hits = _score(rules, body)
    if not scores:
        return out
    total = sum(scores.values())
    # 平票先比 priority（更具体的意图优先），再比分数
    prio = {r["intent"]: int(r.get("priority") or 0) for r in rules}
    top = max(scores, key=lambda k: (scores[k], prio.get(k, 0)))
    confidence = round(scores[top] / total, 4) if total else 0.0
    best = next((r for r in rules if r["intent"] == top), FALLBACK)
    out.update(intent=top, label=best.get("label", top), path=best.get("path", top),
               agent=best.get("agent") or "", confidence=confidence, scores=scores,
               hits=hits, reason="命中 %s" % "、".join(hits[top]))
    if confidence < conf_min:
        # 判不准就退回 chat：宁可让用户自己选入口，也不要把活推错 Agent
        out.update(intent=FALLBACK["intent"], label=FALLBACK["label"],
                   path=FALLBACK["path"], agent="",
                   reason="置信度 %.2f < 阈值 %.2f（命中 %s）"
                          % (confidence, conf_min, "、".join(hits[top])))
    return out


# 分流只针对「一句话指令」。需求正文里必然密集出现界面词（它本来就在描述这些
# 页面与操作），拿去打分就会把整份需求误推给 UI 自动化——实测一份 1.2 万字需求
# 因命中「列表查询/结果页」这类界面词被判 ui_automation，置信度 0.86，用例生成直接
# 被 redirect 掉、一条都没产出。600 字是分界：用户指令极少超过它，而最短的
# 需求文档也远超它。
GATE_MAX_CHARS = 600
# 需求正文的形态特征（与领域无关）：多行、markdown 表格、编号小标题。
# 只靠字数判会漏掉**短章节**——实测一个 332 字的需求片段（8 行 + 一张字段表）
# 仍在 600 阈值内，被当一句话指令分给了 UI 自动化，一条用例都没产出。
_TABLE_ROW = re.compile(r"(?:^|\n)\s*\|[^\n]*\|")
_NUM_HEAD = re.compile(r"(?:^|\n)\s*\d+(?:\.\d+)+\s*\S")


def _looks_like_doc(text: str) -> bool:
    """像需求正文而不像一句话指令。宁可放行生成，也不要把需求挡在门外。"""
    raw = str(text or "")
    lines = [ln for ln in raw.splitlines() if ln.strip()]
    if len(lines) >= 3:
        return True
    return bool(_TABLE_ROW.search(raw) or _NUM_HEAD.search(raw))


def gate(agent: str, text: str, project: str = "") -> dict | None:
    """Agent 入口分流：该走别的 Agent 时返回 redirect，否则 None（放行）。"""
    if not str(text or "").strip():
        return None
    if len(_norm(text)) > GATE_MAX_CHARS:      # 长文=需求正文，不做意图分流
        return None
    if _looks_like_doc(text):                  # 短章节也是需求正文，同样不分流
        return None
    res = route(text, project)
    target = str(res.get("agent") or "")
    if not target or target == agent:
        return None
    return {"redirect": res["intent"], "to": target, "path": res["path"],
            "confidence": res["confidence"], "hits": res.get("hits", {}),
            "message": "这句话看起来属于「%s」（%s，置信度 %.0f%%，命中：%s），"
                       "已转给 %s 处理；如果判错了请直接在对应页面发起。"
                       % (res["label"], res["path"], res["confidence"] * 100,
                          "、".join((res.get("hits") or {}).get(res["intent"], [])[:3]),
                          target)}
