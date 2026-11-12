"""用例执行最小闭环（BSK 通道）：分诊 → 跑只读用例 → 回写结果。

为什么先做「分诊 + 只读」而不是全量执行（2026-11-12 定调）：
- 交付稿里仍有 226 句预期翻不成断言，硬跑只会得到一堆「看起来失败」的假信号；
  所以先按**能不能判**三态分诊（可执行 / 需人工 / 环境问题），把不能判的如实标出来。
- 写类用例（新增/导入/删除/启停）跑完必须还原环境，v1 不碰——先把只读链路跑通，
  避免为了「跑起来」而在测试环境留脏数据（用户红线）。

三态判据（零业务词）：
- 环境问题：用例的「页面菜单」在映射表里对不到路由，或页面打不开；
- 需人工  ：任一步骤解析不出动作，或任一预期翻不成断言（TODO/待确认）；
- 可执行  ：步骤全部解析成动作 + 预期全部有确定性断言 + 只读。

执行动作只有三种（覆盖只读用例绝大多数场景）：
① 打开页面（路由来自映射表，不猜名字）
② 在「F」输入框输入「V」→ 按 label/placeholder 找控件后写值
③ 点击【B】/「B」→ 按可见文本精确匹配后点击
断言只认 `to_contain_text` / `_expect_value` / `to_have_url` 三种，其余转需人工。
"""

from __future__ import annotations

import json
import re
import time

from core.ui import assertion_rules as rules
from core.ui.assertion_tokens import split_expect

__all__ = ["triage", "run", "WRITE_HINT"]

# 写类动作：v1 一律不跑（跑完要还原数据，留给下一版做 teardown）
WRITE_HINT = re.compile(r"保存|提交|新增|新建|创建|导入|上传|删除|移除|启用|停用|禁用|绑定|发布|审核|审批")

_FILL = re.compile(r"[「『]([^」』]{1,20})[」』]\s*(?:输入框|文本框|搜索框)\s*"
                   r"(?:中|内)?\s*(?:输入|填写|录入|填入)\s*[「『]([^」』]{0,40})[」』]")
_CLICK = re.compile(r"点击\s*(?:【([^】]{1,10})】|[「『]([^」』]{1,20})[」』])")
_OPEN = re.compile(r"(?:打开|进入|访问|前往)\s*[「『]([^」』]{1,20})[」』]?(?:页面|菜单)?")
_TEXT = re.compile(r'to_contain_text\("([^"]{1,80})"\)')
_VALUE = re.compile(r'_expect_value\(page,\s*"([^"]{1,20})",\s*"([^"]{0,40})"\)')
_URL = re.compile(r'to_have_url\(re\.compile\(r"([^"]{1,80})"\)\)')


def _steps(text: str) -> list[str]:
    parts = re.split(r"\d+\s*[、.．]\s*", str(text or ""))
    return [p.strip().strip("。；;") for p in parts if p.strip()]


def _route_of(project: str, page: str) -> str:
    """页面菜单 → 真机路由（只认路由表，不按名字猜）。对不上回空串。"""
    from core.generator import expect_ground as eg
    return eg._locate(page, eg._routes(project))


def _asserts(expect: str) -> list[tuple[str, str, str]]:
    """预期 → [(类型, a, b)]；有一句翻不出就返回空（=需人工）。"""
    out = []
    for s in split_expect(expect):
        code, kind, _ = rules._deterministic(s)
        if kind == "todo":
            return []
        m = _VALUE.search(code)
        if m:
            out.append(("value", m.group(1), m.group(2)))
            continue
        m = _URL.search(code)
        if m:
            out.append(("url", m.group(1), ""))
            continue
        m = _TEXT.search(code)
        if m:
            out.append(("text", m.group(1), ""))
            continue
    return out


def triage(cases: list[dict], project: str) -> list[dict]:
    """每条用例判三态。返回 [{case, state, reason, route, steps, asserts}]。"""
    out = []
    for case in cases or []:
        page = str(case.get("页面菜单") or case.get("模块") or "")
        steps = _steps(case.get("测试步骤"))
        asserts = _asserts(case.get("预期结果"))
        acts = []
        bad = ""
        for s in steps:
            m = _FILL.search(s)
            if m:
                acts.append(("fill", m.group(1), m.group(2)))
                continue
            m = _CLICK.search(s)
            if m:
                acts.append(("click", m.group(1) or m.group(2), ""))
                continue
            if _OPEN.search(s):
                continue                      # 打开页面由用例的页面菜单统一处理
            bad = s[:24]
            break
        route = _route_of(project, page)
        if not route:
            state, reason = "环境问题", "页面菜单「%s」对不到真机路由" % page[:16]
        elif not asserts:
            state, reason = "需人工", "预期里有翻不成断言的句子"
        elif bad:
            state, reason = "需人工", "步骤解析不出动作：%s" % bad
        elif WRITE_HINT.search("".join(str(case.get(k) or "") for k in
                                      ("用例标题", "测试步骤"))):
            # 写类判据看标题+步骤：「保存后被转义」这类写操作标题写了、步骤未必写
            state, reason = "需人工", "写类用例（v1 不跑，避免留脏数据）"
        else:
            state, reason = "可执行", ""
        out.append({"case": case, "state": state, "reason": reason,
                    "route": route, "acts": acts, "asserts": asserts})
    return out


_SET_JS = ("((f,v)=>{const q=[...document.querySelectorAll('input,textarea')]"
           ".filter(e=>{const r=e.getBoundingClientRect();"
           "return !!e.getClientRects().length&&r.width>2;});"
           "const hit=q.find(e=>{const t=(e.placeholder||'')+' '+(e.getAttribute('aria-label')||'')"
           "+' '+(e.id||'')+' '+(e.name||'');return t.indexOf(f)>=0;})"
           "||q.find(e=>(e.closest('.u-form-item,div')||{}).innerText"
           "&&String((e.closest('.u-form-item')||e.parentElement||{}).innerText||'').indexOf(f)>=0);"
           "if(!hit)return 'no-field';"
           "const set=Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype,'value').set;"
           "set.call(hit,v);for(const t of ['input','change'])"
           "hit.dispatchEvent(new Event(t,{bubbles:true}));return 'ok';})")
_CLICK_TEXT_JS = ("((t)=>{const vis=e=>{const r=e.getBoundingClientRect();"
                  "return !!e.getClientRects().length&&r.width>2&&r.height>2;};"
                  "const norm=x=>String(x||'').replace(/\\s+/g,'');"
                  # 按钮文案常带空格（「查 询」「登 录」）或图标前后留白：去空白再比，
                  # 再兜 title/aria-label（只有图标的按钮靠这两个才认得出）
                  "const els=[...document.querySelectorAll('button,a,span,div')]"
                  ".filter(e=>vis(e)&&(norm(e.innerText)===norm(t)"
                  "||e.getAttribute('title')===t||e.getAttribute('aria-label')===t));"
                  "if(!els.length)return 'no-el';const el=els[els.length-1];"
                  "for(const k of ['mousedown','mouseup','click'])"
                  "el.dispatchEvent(new MouseEvent(k,{bubbles:true}));return 'ok';})(%s)")
_HAS_TEXT_JS = "document.body.innerText.indexOf(%s)>=0"
_FIELD_VAL_JS = ("(()=>{const q=[...document.querySelectorAll('input,textarea')];"
                 "const f=%s;const hit=q.find(e=>String((e.placeholder||'')+"
                 "(e.getAttribute('aria-label')||'')+(e.name||'')).indexOf(f)>=0);"
                 "return hit?String(hit.value):'__no__';})()")


def _ev(sid: str, js: str):
    from core.ui import recon_bsk_dialog as D
    return D._retry_eval(sid, js, rounds=3)


def _run_one(sid: str, item: dict, base: str) -> tuple[str, str]:
    """跑一条，返回 (PASS/FAIL, 说明)。"""
    from core.ui import recon_bsk as B
    nav = B._nav(sid, base + item["route"])
    if nav.get("error"):
        return "环境问题", "打不开 %s：%s" % (item["route"], str(nav["error"])[:60])
    time.sleep(1.2)
    for kind, a, b in item["acts"]:
        if kind == "fill":
            got = _ev(sid, "%s(%s,%s)" % (_SET_JS, json.dumps(a, ensure_ascii=False),
                                          json.dumps(b, ensure_ascii=False)))
            if got != "ok":
                return "需人工", "控件「%s」定位不到" % a
        else:
            got = _ev(sid, _CLICK_TEXT_JS % json.dumps(a, ensure_ascii=False))
            if got != "ok":
                return "需人工", "按钮/入口「%s」找不到" % a
            time.sleep(0.8)
    for kind, a, b in item["asserts"]:
        if kind == "text":
            ok = _ev(sid, _HAS_TEXT_JS % json.dumps(a, ensure_ascii=False))
            if ok is not True:
                return "FAIL", "页面上没有「%s」" % a[:30]
        elif kind == "url":
            here = _ev(sid, "location.href")
            if not isinstance(here, str) or a not in here:
                return "FAIL", "URL 不含 %s（实际 %s）" % (a, str(here)[:40])
        else:
            got = _ev(sid, _FIELD_VAL_JS % json.dumps(a, ensure_ascii=False))
            if str(got) != str(b):
                return "FAIL", "「%s」取值 %r≠%r" % (a, str(got)[:20], str(b)[:20])
    return "PASS", ""


def run(items: list[dict], project: str, base: str, limit: int = 20,
        verbose: bool = True) -> list[dict]:
    """只执行 state=可执行 的用例；返回带结果的行。"""
    from core.ui import bsk_lifecycle as lc
    from core.ui import recon_bsk as B
    todo = [x for x in items if x["state"] == "可执行"][:limit]
    if not todo:
        return []
    sid = lc.new_session(B._run, B._json_of)
    if not sid:
        raise RuntimeError("BSK 会话启动失败（daemon 未运行？）")
    lc.borrow_user_tab(B._run, B._json_of, sid, base)
    time.sleep(2.0)
    done = []
    try:
        for item in todo:
            state, why = _run_one(sid, item, base)
            item["result"] = state
            item["why"] = why
            done.append(item)
            if verbose:
                print("  %-6s %s %s" % (state, item["case"].get("用例标题", "")[:34], why))
    finally:
        lc.stop_session(B._run, sid)
    return done
