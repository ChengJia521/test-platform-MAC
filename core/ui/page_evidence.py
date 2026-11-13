"""页面证据：断言里要断的文案，页面上到底有没有。

为什么需要：本轮真机实测（2026-10-27 21:00）暴露一类**自己制造的误报**——
需求文档里的措辞（「条件录入成功」「批量查询-历史轨迹」）被当成页面文案去
`to_contain_text`，页面上根本没有这个字，15 条用例因此假失败。截图里页面状态
完全正常，只有断言在喊。

判据很简单：侦察阶段抓的 DOM 快照（`data/kb/selectors/<项目>/*.html`）就是
「这个页面长什么样」的唯一证据。断言要用的字面量如果从没在快照里出现过，
就当它不存在（保持 TODO + 原因），宁可少一条断言，也不制造假失败。

局限（写清楚，免得被当成万能守卫）：
- 快照有静态与「动作后」两种（`<页面>.html` / `<页面>.probe.html`，后者由只读
  探针点完查询时存下），结果区文案已在证据范围内；Toast 这类**瞬时**文案仍
  抓不到 → 那类断言仍可能失败，但那是「需要人工确认文案」的真问题，不属于
  本模块要挡的假失败；
- **有项目、零快照 → 按证据不足拦**（2026-11-01 起）：没有侦察数据时结构性
  断言（role/URL/value）照常产出，文档话术类文本断言降级 TODO——这是与
  「断言必须有页面证据」红线一致的保守行为，也是平台对零配置项目安全的原因。
"""

from __future__ import annotations

import functools
import glob
import json
import os
import re

ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))), "data", "kb", "selectors")

# 只挡「状态反馈类」措辞：它们是文档话术的高发区，也最容易假失败。
_STATUS_HINT = re.compile(r"成功|失败|完成|生效|已保存|已提交")
# 以这些「构件名」结尾的文案是**描述页面结构**（「进入轨迹查询详情页」被 LLM 写成
# 「轨迹查询详情」），页面上没有这样一行字，to_contain_text 必假失败。
# 真机 2026-10-28 test_02/15 各有一条栽在这上面。
_PAGE_NOUN = re.compile(r"(?:详情|页面|列表|面板|弹窗|区域|栏|页)$")


@functools.lru_cache(maxsize=8)
def _text_of(project: str) -> str:
    """该项目全部快照的文本合体（读一次缓存住，98 条用例只读一遍文件）。"""
    buf: list[str] = []
    for p in glob.glob(os.path.join(ROOT, re.sub(r"[\\/:*?\"<>|]", "-",
                                                 str(project or "")), "*.html")):
        try:
            with open(p, encoding="utf-8", errors="ignore") as fh:
                buf.append(fh.read())
        except OSError:
            continue
    return "\n".join(buf)


def _project() -> str:
    """当前生成上下文所属项目（断言缓存持有 project，复用它的作用域）。"""
    try:
        from core.ui import assertion_cache as _cache
        cur = _cache.current()
        return getattr(cur, "project", "") if cur is not None else ""
    except Exception:                       # noqa: BLE001
        return ""


def _dynamic_has(phrase: str, project: str) -> bool:
    """动态文案佐证：提示语/错误态/结果区字段只在动作之后出现，静态快照永远没有，
    由只读探针（`state_probe`）采到 `state_facts` 里。探针异常不拦生成。"""
    try:
        from core.ui import state_facts as _sf
        return _sf.has(phrase, project)
    except Exception:                       # noqa: BLE001
        return False


def has(phrase: str, project: str = "") -> bool:
    """这个字面量在页面快照里出现过吗。

    三态语义（2026-11-01 收紧——通用性判例）：
    - 无项目上下文（离线/单测/独立调用）：无法取证也不归这里管，放行；
    - **有项目但零快照**：按证据不足处理（False → 上游降级 TODO/弱断言）。
      零侦察项目的 926 条文本断言假失败风险就出在旧的「放行」上——平台
      在没有任何页面证据时不该自信，宁可 TODO（与导航断言双佐证同一原则）；
    - 有快照：字面量出现过才算有；快照没有但**探针采到过**也算有
      （2026-11-03：那 8 条「页面查无此词」全是动作后才渲染的文案）。
      动作后快照（`*.probe.html`）与静态快照同等对待：两者都是页面实抓，
      区别只在「要不要先查询一次」。
    """
    proj = project or _project()
    if not str(proj or "").strip():
        return True                         # 无项目上下文：无法取证，放行
    want = str(phrase or "").strip()
    text = _text_of(proj)
    if text and want in text:
        return True
    return _dynamic_has(want, proj)


def corpus(project: str = "") -> str:
    """该项目全部快照的原始文本（空串 = 没侦察过或没项目上下文）。

    给「从整句话里挑页面真实片段」这类操作取语料：逐个子串调 `has()` 会把
    1.5MB 的快照反复扫上百遍，取一次语料自己判断更快。

    动态文案并进来（2026-11-03）：探针采到的提示语/结果区字段本身就是页面真值，
    不并入语料的话，抽片段时仍会把它们当「页面上没有」而放弃。
    """
    proj = project or _project()
    if not str(proj or "").strip():
        return ""
    try:
        from core.ui import state_facts as _sf
        extra = _sf.texts(proj)
    except Exception:                       # noqa: BLE001
        extra = ""
    return "\n".join(t for t in (_text_of(proj), extra) if t)


def check(phrase: str, project: str = "") -> str:
    """三态判定：'hit'（快照里有）/ 'miss'（快照里没有）/ 'none'（无从核对）。

    none 的两种来源：无项目上下文、有项目但零快照。核对类报告（env_copy_audit）
    需要区分「不符」与「未核对」——把 none 当 miss 会把没侦察的项目全判错，
    违反「没有事实就没有资格判别人错」。
    """
    proj = project or _project()
    if not str(proj or "").strip():
        return "none"
    want = str(phrase or "").strip()
    text = _text_of(proj)
    if text and want in text:
        return "hit"
    if _dynamic_has(want, proj):
        return "hit"                        # 探针采到过的动态文案
    return "miss" if text else "none"


def suspicious(phrase: str, module: str = "") -> str:
    """返回「为什么这条文案不该拿来断言」，空串表示没问题。"""
    lit = str(phrase or "").strip()
    if not lit:
        return ""
    # ① 模块名当页面文案：同一模块常有多套标题（批量查询-实时位置/历史轨迹），
    #    断死一个模块名会随上下文变化而假失败（实测 5 条）。
    if module and (lit == module or lit in module):
        return f"「{lit}」是模块名，不能当页面文案断言"
    # ①b 形如「批量查询-历史轨迹」的菜单/模块名：跨上下文会变，断死必假失败。
    if "-" in lit and not re.search(r"[A-Za-z0-9]", lit):
        return f"「{lit}」像模块/菜单名，不能当页面文案断言"
    # ② 文档话术：快照里没有这个字，说明页面不展示（实测 15 条假失败）。
    if _STATUS_HINT.search(lit) and not has(lit):
        return f"「{lit}」在页面快照中不存在（文档措辞，不可断言）"
    # ③ 页面/构件名：描述的是「进了哪个界面」，不是页面上的一行字。
    if _PAGE_NOUN.search(lit) and not has(lit):
        return f"「{lit}」是页面/构件名，不是页面正文文案"
    return ""

def save_page(kb: str, fname: str, html: str, same: int = 0, total: int = 0) -> None:
    """落页面快照；除同源 iframe 外还有跨域 iframe 时登记一笔。

    跨域 iframe 的内容读不到（浏览器同源策略），下游看到的是「页面上没有这些
    控件」，会误判成需求写错或控件改名。留痕才能区分「真没有」与「没采到」。
    """
    try:
        with open(os.path.join(kb, fname + ".html"), "w", encoding="utf-8") as fh:
            fh.write(html)
    except OSError:
        return
    if total > same:
        try:
            with open(os.path.join(kb, fname + ".frames.json"), "w",
                      encoding="utf-8") as fh:
                json.dump({"same_origin": same, "cross_origin": total - same,
                           "note": "跨域 iframe 内容无法读取（浏览器同源策略），"
                                   "这部分控件未采到"},
                          fh, ensure_ascii=False, indent=1)
        except OSError:
            pass


__all__ = ["has", "corpus", "check", "suspicious", "save_page"]