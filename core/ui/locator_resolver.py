"""运行时定位降级链（链头）：KB 回放 → CACHE →（交给语义链/降级链后半段）。

为什么单独一层：2026-10-28 真机 65 条失败里一大半是「定位到了但定位得不可靠」
——同一个按钮这次 role 命中、下次 CSS 兜底，谁也说不清它走了哪条路。降级链把
「定位来源层级」变成一等公民：每次命中都记 level，失败产物（截图 +
locator_fail_*.json）把整条链的走法带出来，归因不再靠猜。

层级（全局唯一，禁止混用）：
    KB     heal_kb.json 持久化补丁回放（人工/归因落盘的确定性定位）
    CACHE  运行时 LRU（键 = 页面URL:动作:目标）
    L1     语义序列（映射表 role/placeholder/id + role→label→text→title→css）
    L2     contains 推断（scope 内 name/placeholder/text 模糊命中）
    L2.5   结构相似度（与快照页签名比对 + 结构路径候选，命中必带复核警告）
    L3S    结构唯一兜底（S=structural，与 L3 AI 是两回事，互不借用）
    L4     坐标兜底（默认关闭，UI_L4=1 才试；低置信拒绝盲点）

环境变量：UI_SELF_HEAL（=0 仅走 L1）、UI_L4、UI_LOCATOR_TIMEOUT_MS、
UI_LOCATOR_BUDGET_MS（单步累计定位预算，默认 45s）、UI_L25_THRESHOLD。本文件是注入生成脚本的运行时块 + 生成期 KB 读取；
降级链后半段（L2/L2.5/L3S/L4）在 core/ui/locator_heal.py。
"""

from __future__ import annotations

import json
import os

# heal_kb.json 的条目形状（人工或归因工具写入，生成期原样注入脚本）：
# {"<项目>": {"<URL路径>|<动作>|<目标>": {"css": "..."} | {"role","name"}
#            | {"placeholder": "..."} | {"struct": "..."} | {"point":[x,y],"conf":0.9}}}
HEAL_KB_FILE = ("data", "kb", "heal_kb.json")


def heal_kb_path(root: str = "") -> str:
    base = root or os.getcwd()
    return os.path.join(base, *HEAL_KB_FILE)


def load_kb_patches(project: str, root: str = "") -> dict:
    """读某项目的持久化补丁：顶层按项目分节；没有分节时按扁平表兼容。"""
    path = heal_kb_path(root)
    if not os.path.isfile(path):
        return {}
    try:
        data = json.load(open(path, encoding="utf-8"))
    except Exception:                              # noqa: BLE001  坏文件不拦生成
        return {}
    if not isinstance(data, dict):
        return {}
    node = data.get(project)
    if isinstance(node, dict):
        return {k: v for k, v in node.items() if isinstance(v, dict)}
    # 扁平兼容：键长得像补丁键（含两个 | 分隔）才收，避免把别的项目整节误吞。
    flat = {}
    for k, v in data.items():
        if isinstance(v, dict) and k.count("|") == 2:
            flat[k] = v
    return flat


# ---------------------------------------------------------------- 运行时块
RESOLVER_CORE = '''
# --------------------------------------------------------------- 定位降级链
# 层级唯一可辨识：KB / CACHE / L1 / L2 / L2.5 / L3S / L4 —— 每次命中都留痕，
# 非唯一/低置信命中拒绝或降级为 warning，绝不静默通过。
import json as _json

UI_SELF_HEAL = os.environ.get("UI_SELF_HEAL", "1") != "0"
UI_L4 = os.environ.get("UI_L4", "0") == "1"
UI_ASSERT_USE_FIRST = os.environ.get("UI_ASSERT_USE_FIRST", "0") == "1"
try:
    UI_L25_THRESHOLD = float(os.environ.get("UI_L25_THRESHOLD", "0.75"))
except ValueError:
    UI_L25_THRESHOLD = 0.75
try:
    UI_LOCATOR_TIMEOUT_MS = int(os.environ.get("UI_LOCATOR_TIMEOUT_MS", "15000"))
except ValueError:
    UI_LOCATOR_TIMEOUT_MS = 15000

# 单步累计定位预算：被遮罩的 click 每次吃满 30s、候选 10+ 能叠到 300s，
# 所以整条降级链（含 KB/CACHE 复核、_ready 等待、各层兜底）按步封顶 45s；
# 耗尽即跳过重试轮、落入 _loc_fail（截图+产物+归因），禁止逐级各试满超时。
try:
    _LOC_BUDGET_MS = int(os.environ.get("UI_LOCATOR_BUDGET_MS", "45000"))
except ValueError:
    _LOC_BUDGET_MS = 45000
_LOC_DEADLINE = [0.0]    # 当前步预算截止时刻（time.time() 秒）；0 = 未启用（行为不变）


def _loc_budget_begin() -> None:
    """每步重置预算：顶层 helper（_click_named/_field/_select_value）入口各调一次。"""
    if _LOC_BUDGET_MS > 0:
        _LOC_DEADLINE[0] = time.time() + _LOC_BUDGET_MS / 1000.0


def _loc_exhausted() -> bool:
    """本步定位预算是否已耗尽（未启用恒 False，重试轮照走）。"""
    return _LOC_BUDGET_MS > 0 and _LOC_DEADLINE[0] > 0 and time.time() >= _LOC_DEADLINE[0]


def _loc_left_ms(default: int) -> int:
    """等待超时取「剩余预算」与 default 的较小值；未启用原样，耗尽返 1ms 快速失败。"""
    if not (_LOC_BUDGET_MS > 0 and _LOC_DEADLINE[0] > 0):
        return default
    left = int((_LOC_DEADLINE[0] - time.time()) * 1000)
    if left <= 0:
        return 1
    return min(left, default) if default > 0 else left


KB_PATCHES = {}      # 生成器注入：heal_kb.json 的持久化补丁（level=KB）
PAGE_SIGS = {}       # 生成器注入：快照页文本签名（L2.5 相似度用）
REG_STRUCTS = {}     # 生成器注入：注册表的结构路径候选（L2.5 用）
_LOC_TRACE = []      # [(key, level, note)] 全链留痕，失败产物带上
_LOC_CACHE = {}      # 运行时 LRU：key → (level, build)
_LOC_CACHE_MAX = 128
_LOC_NEST = [0]      # 降级链内再定位不再进链（防递归）


def _loc_page_key(page) -> str:
    try:
        raw = str(page.url or "")
    except Exception:                              # noqa: BLE001
        raw = ""
    return raw.split("?")[0].rstrip("/") or "/"


def _loc_key(page, action, target) -> str:
    return "%s|%s|%s" % (_loc_page_key(page), action, str(target or "").strip())


def _loc_record(key, level, note="") -> None:
    """命中留痕：L1 是常态不打屏，其余层级必须可见（含复核警告）。"""
    _LOC_TRACE.append((key, level, note))
    if level != "L1":
        print("[locator] %s -> %s%s" % (key, level, ("（%s）" % note) if note else ""))


def _loc_cache_put(key, level, build) -> None:
    if build is None:
        return
    if len(_LOC_CACHE) >= _LOC_CACHE_MAX:
        _LOC_CACHE.pop(next(iter(_LOC_CACHE)))
    _LOC_CACHE[key] = (level, build)


def _loc_verify(loc):
    """缓存/KB 的定位器必须复核（页面随时会变）：count>=1 且可见才算命中。"""
    try:
        if loc.count() == 0:
            return None
    except Exception:                              # noqa: BLE001
        return None
    return _vis_first(loc)


def _kb_build(patch):
    """把 heal_kb 补丁变成「建定位器」的闭包；形状不支持返回 None。"""
    def build(page):
        css = str(patch.get("css") or "")
        if css:
            return page.locator(css)
        role, name = str(patch.get("role") or ""), str(patch.get("name") or "")
        if role and name:
            return page.get_by_role(role, name=name)
        ph = str(patch.get("placeholder") or "")
        if ph:
            return page.get_by_placeholder(ph)
        return None
    return build


def _resolve_entry(page, action, target):
    """链头：KB 回放 → CACHE。复核通过才返回 (locator, level)，否则 (None, "")。"""
    if _LOC_NEST[0]:
        return None, ""
    key = _loc_key(page, action, target)
    patch = (globals().get("KB_PATCHES") or {}).get(key)
    if isinstance(patch, dict):
        build = _kb_build(patch)
        try:
            loc = build(page)
        except Exception:                          # noqa: BLE001
            loc = None
        got = _loc_verify(loc) if loc is not None else None
        if got is not None:
            _loc_record(key, "KB", "heal_kb 补丁回放")
            return got, "KB"
    cached = _LOC_CACHE.get(key)
    if cached:
        level, build = cached
        try:
            got = _loc_verify(build(page))
        except Exception:                          # noqa: BLE001
            got = None
        if got is not None:
            _loc_record(key, level, "缓存复用")
            return got, level
    return None, ""


def _resolve_exit(page, action, target, kind):
    """链尾：语义链（L1）失败后的降级 L2 → L2.5 → L3S → L4。

    返回 (locator, level)；L4 坐标点击已就地执行时返回 (None, "L4")。
    """
    if _LOC_NEST[0] or not UI_SELF_HEAL:
        return None, ""
    key = _loc_key(page, action, target)
    _LOC_NEST[0] += 1
    try:
        got, level, note, build = _heal_chain(page, action, target, kind)
    finally:
        _LOC_NEST[0] -= 1
    if level == "L4":                              # 坐标动作已执行，无定位器可回
        _loc_record(key, "L4", note)
        return None, "L4"
    if got is None:
        return None, ""
    _loc_record(key, level, note)
    _loc_cache_put(key, level, build)
    return got, level


def _loc_fail(page, action, target, tried) -> None:
    """全链失败：截图 + locator_fail_*.json + 可读报错（进失败归因/缺陷草稿）。"""
    key = _loc_key(page, action, target)
    info = {"time": time.strftime("%Y-%m-%d %H:%M:%S"),
            "url": _loc_page_key(page), "action": action,
            "target": str(target), "tried": str(tried),
            "levels": ["%s %s" % (k, v) for k, v, *_n in _LOC_TRACE[-30:]
                       if k == key],
            "self_heal": UI_SELF_HEAL, "l4": UI_L4, "body": _body_head(page),
            "budget_ms": _LOC_BUDGET_MS,
            "budget_exhausted": _loc_exhausted()}
    bnote = ("；本步定位预算 %dms 已耗尽（各层不再逐一试满超时）" % _LOC_BUDGET_MS
             if _loc_exhausted() else "")
    shot = _snap(page, "locator_fail")
    if shot:
        info["screenshot"] = shot
    try:
        base = os.path.dirname(os.path.abspath(globals().get("__file__") or "."))
        path = os.path.join(base, "locator_fail_%s.json" % time.strftime("%H%M%S"))
        with open(path, "w", encoding="utf-8") as f:
            _json.dump(info, f, ensure_ascii=False, indent=1)
        print("[locator-fail] %s" % path)
    except Exception:                              # noqa: BLE001  产物失败不吞真错
        path = ""
    if action == "click":
        raise AssertionError(
            "找不到可点击的「%s」（已试：%s；降级链 L2/L2.5/L3S%s 全部未命中%s，"
            "现场：%s%s）"
            % (target, tried, "/L4" if UI_L4 else "", bnote,
               info.get("body", "")[:80],
               ("；产物：%s" % path) if path else "")) from None
    raise AssertionError(
        "找不到字段「%s」：placeholder / aria-label / title / id / name / label "
        "均未命中，降级链 L2/L2.5/L3S 全部未命中%s（现场：%s%s）"
        % (target, bnote, info.get("body", "")[:80],
           ("；产物：%s" % path) if path else "")) from None
'''
