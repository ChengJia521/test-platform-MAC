"""页面状态事实库：只有「触发之后」才会出现的文案，静态快照永远抓不到。

为什么需要（2026-11-03 跑批复盘）：8 条 TODO 全栽在同一类——toast
（「文件上传成功」）、结果区字段（里程/速度/概要数据）都是动作完成之后才渲染的，
静态 DOM 快照里一个字都抓不到，断言层按「无页面证据」降级 TODO。
这些文案其实是**可自动取得**的真值：只读探针（`state_probe`）在页面上依次做
「空提交 / 非法输入 / 超长 / 时间倒序 / 区间越界 / 有效取值」，每次动作前后
diff 可见文本，新出现的行就是这一类文案——零 token、纯规则。

判定优先级：静态快照（`page_evidence`）优先，本库补它抓不到的动态部分。
两者都是页面实抓，差别只在「要不要先触发一次」。每条事实都带触发条件与截图，
人工复核时能直接对照「动作 → 出现什么字」。

三态与 `page_facts` 一致：没探过 ≠ 页面上没有。本库只回答「见过」，不回答「没有」。
"""

from __future__ import annotations

import functools
import glob
import json
import os
import re
import time

# core/ui/state_facts.py → 上三级 = test-platform 根
_KB = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))), "data", "kb", "states")

MIN_LEN = 2             # 单字符（数字/标点）没有断言价值，还极易假命中
MAX_LEN = 120           # 超过这个长度更像整段 DOM 转储，不是一句提示
_PURE_NOISE = re.compile(r"^[\d\s:：.,，/\\\-—_()（）%]+$")
# 控件自带文案（日期弹层的月份/年份/星期、弹层的确定/清空）：任何项目都有，
# 断言用不上，反而会把「探针打开了日历」当成「页面报了一句提示」。
_UI_CHROME = re.compile(r"^(清空|确定|取消|关闭|今天|本周|上周|上月|下月|上一年|下一年|"
                        r"星期[一二三四五六日天]|\d{1,4}\s*[年月日]|"
                        r"\d{1,2}:\d{2}(:\d{2})?)$")


def safe_project(project: str) -> str:
    return re.sub(r"[\\/:*?\"<>|]", "-", str(project or "").strip()) or "未命名"


def page_name(path: str) -> str:
    """`/vehicle-query` → `vehicle-query`；根路径给 `root`（与映射表同规则）。"""
    name = re.sub(r"[^A-Za-z0-9_.\-]+", "-", str(path or "").strip()).strip("-")
    return name or "root"


def dir_of(project: str) -> str:
    return os.path.join(_KB, safe_project(project))


def file_of(project: str, path: str) -> str:
    return os.path.join(dir_of(project), page_name(path) + ".json")


def shot_of(project: str, path: str, probe: str) -> str:
    """某次试探的证据截图（与 json 同目录，便于整目录归档）。

    文件名保留试探名原文（含页签后缀）：不同页签的同名试探必须能区分，
    否则后一轮会把前一轮的截图覆盖掉。只替换路径非法字符，中文照留。
    """
    safe = re.sub(r'[\\/:*?"<>|]', "-", str(probe or "probe"))
    return os.path.join(dir_of(project), "%s.%s.png" % (page_name(path), safe))


def keep(text: str) -> bool:
    """这条文案值不值得入库。纯噪声（数字/时间戳/符号）一律丢，免得污染证据。"""
    t = str(text or "").strip()
    if not (MIN_LEN <= len(t) <= MAX_LEN):
        return False
    if _PURE_NOISE.match(t) or _UI_CHROME.match(t):
        return False
    return True


def save(project: str, path: str, probes: list[dict], url: str = "") -> str:
    """写一页的探针结果（保留其它页、保留同页其它页签的结果），返回文件路径。

    `probes` 每项：{name, action, added:[文案…], shot, error}。**按 name 合并**：
    一个页面会在多个页签各跑一轮（同名试探在不同页签下是不同的控件），
    所以探针把页签名并进 name（`empty_submit@页签A`），这里按 name 去重即可——
    同一次试探重跑覆盖旧结果，不同页签的两轮共存。
    """
    whole = load_raw(project)
    key = page_name(path)
    page_old = whole.get(key) or {}
    old = (page_old.get("probes") or [])
    merged: dict[str, dict] = {str(p.get("name") or ""): p for p in old if isinstance(p, dict)}
    for p in probes or []:
        merged[str(p.get("name") or "")] = dict(
            p, added=[t for t in (p.get("added") or []) if keep(t)])
    # sig/sig_at 是门控基准，重探写回 probes 时不能丢（丢了下次永远没基准可比）
    whole[key] = {
        **{k: v for k, v in page_old.items() if k.startswith("sig")},
        "path": path, "url": url, "at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "probes": list(merged.values()),
    }
    whole["_meta"] = {"project": project, "updated": time.strftime("%Y-%m-%d %H:%M:%S")}
    out = file_of(project, path)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(whole, fh, ensure_ascii=False, indent=1)
    reset_cache()
    return out


def load_raw(project: str) -> dict:
    """本项目全部页的原始内容（坏文件跳过，绝不让一个脏 json 毁掉生成）。

    `_` 前缀文件是台账（`_stale.json`），不是页面事实，不参与合并。

    **按页取新者**（2026-11-18 真机实证）：每份文件都带全量页快照（`save`
    写回整个 whole），简单 `update` 会让字母序靠后的**旧副本**覆盖刚采到的
    新探针——`dialog_required_*` 明明落盘，catalog 却看不见。`at` 是
    `YYYY-MM-DD HH:MM:SS`，字典序即时间序；缺 `at` 视作最旧。
    """
    out: dict = {}
    for path in sorted(glob.glob(os.path.join(dir_of(project), "*.json"))):
        if os.path.basename(path).startswith("_"):
            continue
        try:
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
        except Exception:                       # noqa: BLE001
            continue
        if not isinstance(data, dict):
            continue
        for k, v in data.items():
            if k.startswith("_"):
                continue
            old = out.get(k)
            if old is not None and str(old.get("at") or "") > str((v or {}).get("at") or ""):
                continue
            out[k] = v
    return out


@functools.lru_cache(maxsize=8)
def _index(project: str) -> dict:
    """文案 → 证据来源 {probe, page, action, shot}。首条胜出（先探到的更靠前）。"""
    idx: dict = {}
    for key, page in load_raw(project).items():
        for p in (page or {}).get("probes") or []:
            src = {"probe": p.get("name") or "", "page": page.get("path") or key,
                   "page_url": page.get("url") or "",
                   "action": p.get("action") or "", "shot": p.get("shot") or ""}
            for text in p.get("added") or []:
                idx.setdefault(text, src)
    return idx


def _project() -> str:
    """当前生成上下文所属项目（与 `page_evidence` 复用同一作用域，不另造状态）。"""
    try:
        from core.ui import assertion_cache as _cache
        cur = _cache.current()
        return getattr(cur, "project", "") if cur is not None else ""
    except Exception:                           # noqa: BLE001
        return ""


def has(phrase: str, project: str = "") -> bool:
    """这句文案在探针采到的动态文本里出现过吗（子串命中，与快照判定同粒度）。"""
    return bool(why(phrase, project))


def why(phrase: str, project: str = "") -> dict:
    """命中时返回证据（哪次试探、哪个页面、截图），未命中返回空 dict。

    只做子串匹配、不做「不存在」的判定：探针没跑过或没覆盖到的页面，
    这里同样返回空——调用方不能把它当「页面上没有」。
    """
    want = str(phrase or "").strip()
    proj = project or _project()
    if not want or not str(proj or "").strip():
        return {}
    for text, src in _index(safe_project(proj)).items():
        if want in text:
            return dict(src, text=text)
    return {}


def texts(project: str = "") -> str:
    """全部动态文案拼成一段语料（供 `page_evidence.corpus` 挑真实片段）。"""
    proj = safe_project(project or _project())
    if not proj:
        return ""
    return "\n".join(_index(proj).keys())


def catalog(project: str = "") -> list[dict]:
    """按页面列出的全部事实（给侦察结果页展示「探针采到什么」）。"""
    out: list[dict] = []
    proj = safe_project(project or _project())
    if not proj:
        return out
    for key, page in load_raw(proj).items():
        for p in (page or {}).get("probes") or []:
            added = [t for t in (p.get("added") or []) if keep(t)]
            msgs = [t for t in (p.get("msgs") or []) if keep(t)]
            if not added and not msgs:
                continue
            out.append({"page": page.get("path") or key, "url": page.get("url") or "",
                        "probe": p.get("name") or "", "action": p.get("action") or "",
                        "added": added, "msgs": msgs, "shot": p.get("shot") or "",
                        "error": p.get("error") or ""})
    return out


def summary(project: str = "") -> dict:
    """一句话统计：几页 / 几次试探 / 几条事实（页面顶部展示用）。"""
    cat = catalog(project)
    return {"pages": len({c["page"] for c in cat}), "probes": len(cat),
            "texts": len({t for c in cat for t in c["added"]})}


def reset_cache() -> None:
    """测试用：清缓存（换项目/写完文件后要重新读）。"""
    _index.cache_clear()
