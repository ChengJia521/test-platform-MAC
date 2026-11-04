"""缺陷闭环的「最后一段」：把归因结果推成缺陷单（Webhook）。

分层（谁管什么，别重复造轮子）：
- `core/ui/failure_taxonomy.classify`：单条失败信息 → F/C/E/B/S + root + 修法；
- `core/ui/defect_draft`：归因收敛成五类 + 出 markdown 草稿（人看）；
- **本模块**：草稿 → 缺陷系统 payload（机器读），带**指纹去重**与 **dry-run**。

三条设计红线：
1. **默认 dry-run**。`enabled` 默认 False、`dry_run` 默认 True：没配 url 也绝不发请求，
   只把 payload 落盘成 `defect_push.json` 供人核对——推送是不可逆副作用，不能靠
   「跑起来再说」。
2. **只推产品缺陷**。`用例缺陷`（页面没到/前置缺失）与 `数据依赖`（暂无数据/接口报错）
   是平台自己该修的，推给开发只会制造噪音 → 由 `push_categories` 白名单挡掉。
3. **指纹幂等**。同一 run 重跑、或连续两次全量，同一条失败不能开两张单：
   指纹 = 用例名 + 分类 + 元素 + 现象（去数字/去空白后）的 sha1；已成功推送的指纹
   记进 state 文件，下次直接 skip。失败**不写** state，下次还会重试。

config 放 `data/projects/<项目>/data/defect_webhook.json`（项目级），字段见
`default_config()`；token 只从环境变量读（`token_env`），不落盘。
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import urllib.request

from core.ui import defect_draft as _dd

# 三种缺陷系统模板：字段名不同，语义一致（标题/详情/严重度/优先级/负责人）。
TEMPLATES = ("zentao", "yunxiao", "generic")

DEFAULT_PUSH_CATS = ("定位层级", "断言", "地图依赖")

# 归一化指纹时要抹掉的噪声：数字（行号/耗时/时间戳）、十六进制地址、引号。
_NOISE_RE = re.compile(r"[0-9a-f]{8,}|\d+(?:\.\d+)?|[\s'\"`]+", re.I)


def default_config() -> dict:
    """默认配置：一切「会发出去」的开关都关着。"""
    return {
        "enabled": False,          # 总开关：False = 连 dry-run 产物都不写
        "dry_run": True,           # True = 只落 payload，不发 HTTP
        "template": "generic",     # zentao / yunxiao / generic
        "url": "",                 # webhook / API 地址
        "method": "POST",
        "token_env": "DEFECT_WEBHOOK_TOKEN",   # token 走环境变量，不进配置文件
        "headers": {},             # 额外头（如 Content-Type / 项目标识）
        "timeout": 8,
        "push_categories": list(DEFAULT_PUSH_CATS),
        "dedupe": True,
        "state_file": "",          # 空 = data/projects/<项目>/data/defect_push_state.json
        "tpl_fields": {},          # 模板字段覆盖（如 {"product": 3}）
        "title_prefix": "[UI自动化]",
    }


def _data_dir(project: str) -> str:
    """项目数据目录；项目为空则退到 `data/`（保持离线单测可跑）。"""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if project:
        return os.path.join(root, "data", "projects", project, "data")
    return os.path.join(root, "data")


def load_config(project: str = "", path: str = "") -> dict:
    """读项目级 config，缺省项用默认值补齐；文件坏了也不抛（就当没配）。

    路径走 core/project_config.py（config/ 优先，遗留 data/ 兜底）。
    """
    cfg = default_config()
    if not path:
        try:
            from core import project_config as _pc
            path = _pc.path(project, "defect_webhook.json", scope="project") or ""
        except Exception:                      # noqa: BLE001
            path = ""
    p = path or os.path.join(_data_dir(project), "defect_webhook.json")
    if os.path.isfile(p):
        try:
            with open(p, encoding="utf-8") as f:
                raw = json.load(f)
        except Exception:                          # noqa: BLE001
            raw = {}
        if isinstance(raw, dict):
            cfg.update({k: v for k, v in raw.items() if v is not None})
    cfg["_path"] = p
    return cfg


def _norm(text: str) -> str:
    """指纹归一化：抹掉数字与空白，避免「第 3 行」和「第 4 行」被当成两个缺陷。"""
    return _NOISE_RE.sub("", str(text or "")).lower()


def fingerprint(item: dict) -> str:
    """一条失败 → 稳定指纹（同一条失败跨 run 必须相同）。"""
    case = str((item or {}).get("case") or "")
    # nodeid 里带绝对路径与 `[chromium]`，只留最后的函数名
    case = re.sub(r"^.*?::", "", case)
    case = re.sub(r"\[[^\]]*\]$", "", case)
    raw = "|".join([_norm(case),
                    _norm((item or {}).get("category")),
                    _norm((item or {}).get("element")),
                    _norm((item or {}).get("why"))[:120]])
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def _steps_text(item: dict, run_dir: str) -> str:
    """缺陷单的复现步骤：人能照着点的最小信息集。"""
    lines = ["【所属用例】%s" % (item.get("case") or "—"),
             "【失败分类】%s（%s / %s）" % (item.get("category"), item.get("cls"),
                                          item.get("root")),
             "【失败元素】%s" % (item.get("element") or "—"),
             "【现象】%s" % (item.get("why") or "—"),
             "【修复建议】%s" % (item.get("fix") or "待人工分析")]
    if item.get("locator_levels"):
        lines.append("【定位降级轨迹】%s" % "；".join(item["locator_levels"]))
    shot = str(item.get("screenshot") or "")
    if shot:
        lines.append("【截图】%s" % shot)
    lines.append("【运行目录】%s" % run_dir)
    return "\n".join(lines)


def build_payload(item: dict, template: str = "generic", cfg: dict | None = None,
                  run_dir: str = "") -> dict:
    """一条失败 → 目标系统的缺陷 payload（不同模板字段名不同，语义一样）。"""
    cfg = cfg or default_config()
    tpl = template if template in TEMPLATES else "generic"
    title = "%s%s" % (cfg.get("title_prefix") or "",
                      "%s：%s" % (item.get("category") or "缺陷",
                                  str(item.get("why") or item.get("case") or "")[:60]))
    steps = _steps_text(item, run_dir)
    fp = fingerprint(item)
    sev = {"定位层级": 3, "断言": 3, "地图依赖": 2}.get(str(item.get("category")), 3)
    if tpl == "zentao":
        body = {"product": 1, "module": 0, "title": title[:80], "steps": steps,
                "severity": sev, "pri": sev, "type": "codeerror",
                "openedBy": "ui-automation", "assignedTo": ""}
    elif tpl == "yunxiao":
        body = {"subject": title[:80], "description": steps,
                "workitemTypeIdentifier": "bug", "priority": sev,
                "assignedTo": ""}
    else:
        body = {"title": title[:80], "detail": steps,
                "category": item.get("category"), "case": item.get("case"),
                "element": item.get("element"), "fix": item.get("fix"),
                "screenshot": item.get("screenshot") or "",
                "severity": sev, "fingerprint": fp,
                "source_run": os.path.basename(run_dir.rstrip("/\\"))}
    # tpl_fields 只覆盖模板**本来就有**的字段：把禅道的 product/module
    # 硬塞进自研模板会让下游字段校验失败（且没人看得出是谁塞的）。
    body.update({k: v for k, v in (cfg.get("tpl_fields") or {}).items()
                 if k in body})
    return body


def _state_path(project: str, cfg: dict) -> str:
    if cfg.get("state_file"):
        return str(cfg["state_file"])
    return os.path.join(_data_dir(project), "defect_push_state.json")


def _load_state(path: str) -> dict:
    if not os.path.isfile(path):
        return {"pushed": {}}
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except Exception:                              # noqa: BLE001
        return {"pushed": {}}
    if not isinstance(data, dict):
        return {"pushed": {}}
    data.setdefault("pushed", {})
    return data


def _save_state(path: str, state: dict) -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)          # 原子替换：半截文件会让下次启动读不到 state


def _post(url: str, body: dict, cfg: dict, sender=None) -> dict:
    """发一条。sender 仅供单测注入（默认 urllib）——不发真实请求也能验流程。"""
    if sender is not None:
        return sender(url, body, cfg)
    headers = {"Content-Type": "application/json"}
    token = os.environ.get(str(cfg.get("token_env") or ""), "")
    if token:
        headers["Authorization"] = "Bearer %s" % token
    headers.update({str(k): str(v) for k, v in (cfg.get("headers") or {}).items()})
    req = urllib.request.Request(
        url, data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers=headers, method=str(cfg.get("method") or "POST"))
    try:
        with urllib.request.urlopen(req, timeout=int(cfg.get("timeout") or 8)) as r:
            txt = r.read(2000).decode("utf-8", "replace")
            return {"ok": 200 <= int(getattr(r, "status", 200)) < 300, "code": r.status,
                    "body": txt[:400]}
    except Exception as e:                        # noqa: BLE001
        return {"ok": False, "code": 0, "body": "%s: %s" % (type(e).__name__, e)}


def push(run_dir: str, project: str = "", config: str = "",
         dry_run: bool | None = None, sender=None) -> dict:
    """一个 run 目录 → 推送结果汇总（同时落 `defect_push.json`）。

    返回 {ok, enabled, dry_run, template, total, pushed, skipped, failed,
          by_cat, artifact, items}；`items` 每条带 `fingerprint` 与 `action`
    （pushed / skipped-duplicate / skipped-category / failed / dry-run）。
    """
    cfg = load_config(project, config)
    out = {"ok": True, "enabled": bool(cfg.get("enabled")), "dry_run": True,
           "template": str(cfg.get("template") or "generic"), "total": 0,
           "pushed": 0, "skipped": 0, "failed": 0, "by_cat": {},
           "artifact": "", "items": []}
    if not cfg.get("enabled"):
        out["note"] = "enabled=false：未推送（%s）" % cfg.get("_path")
        return out
    dry = bool(cfg.get("dry_run")) if dry_run is None else bool(dry_run)
    out["dry_run"] = dry
    diag = _dd.diagnose_failures(run_dir, project)
    allow = tuple(cfg.get("push_categories") or DEFAULT_PUSH_CATS)
    state_path = _state_path(project, cfg)
    state = _load_state(state_path) if cfg.get("dedupe", True) else {"pushed": {}}
    seen = state["pushed"]
    url = str(cfg.get("url") or "")
    if not dry and not url:
        out.update(ok=False, note="dry_run=false 但 url 为空 —— 拒绝推送（不发无名请求）")
        return out

    for it in diag.get("items") or []:
        rec = {"case": it.get("case"), "category": it.get("category"),
               "fingerprint": fingerprint(it), "action": "", "code": 0}
        out["total"] += 1
        out["by_cat"][it.get("category")] = out["by_cat"].get(it.get("category"), 0) + 1
        if it.get("category") not in allow:
            rec["action"] = "skipped-category"       # 用例缺陷/数据依赖不推
            out["skipped"] += 1
            out["items"].append(rec)
            continue
        if rec["fingerprint"] in seen:
            rec["action"] = "skipped-duplicate"      # 同一失败不开第二张单
            out["skipped"] += 1
            out["items"].append(rec)
            continue
        payload = build_payload(it, out["template"], cfg, run_dir)
        rec["payload"] = payload
        if dry:
            rec["action"] = "dry-run"
            out["pushed"] += 1                       # dry-run 也算「可推条数」
            out["items"].append(rec)
            continue
        res = _post(url, payload, cfg, sender)
        rec["code"] = res.get("code")
        rec["action"] = "pushed" if res.get("ok") else "failed"
        if res.get("ok"):
            out["pushed"] += 1
            seen[rec["fingerprint"]] = {"case": it.get("case"),
                                        "at": os.path.basename(run_dir.rstrip("/\\"))}
        else:
            out["failed"] += 1
            rec["error"] = str(res.get("body"))[:200]
        out["items"].append(rec)

    if not dry and out["pushed"] and cfg.get("dedupe", True):
        _save_state(state_path, state)               # 只有成功的才落 state（失败下次重试）
    out["state"] = state_path
    out["ok"] = out["failed"] == 0
    art = os.path.join(run_dir, "defect_push.json")
    try:
        os.makedirs(run_dir, exist_ok=True)
        with open(art, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=1)
        out["artifact"] = art
    except Exception:                              # noqa: BLE001
        pass
    return out
