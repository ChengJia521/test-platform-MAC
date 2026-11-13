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

from core.run_teardown import stamp as _stamp
from core.ui import assertion_rules as rules
from core.ui.assertion_tokens import split_expect

__all__ = ["triage", "run", "WRITE_HINT"]

# 需要独立会话的用例：当前会话带着登录态，跑「未登录直接访问」永远看不到跳转，
# 会得到一条必假失败（实测「未登录直接访问反馈列表」判 FAIL）。这类不是用例错，
# 是执行环境缺一个干净会话——判需人工，等人配好再跑。
_NOAUTH = re.compile(r"未登录|未登陆|登出|退出登录|会话过期|登录态失效|跳转登录")

# 写类动作：默认不跑（跑完要还原数据）；开 --write 才跑，且必走 teardown
WRITE_HINT = re.compile(r"保存|提交|新增|新建|创建|导入|上传|删除|移除|启用|停用|禁用|绑定|发布|审核|审批")

_FILL = re.compile(r"[「『]([^」』]{1,20})[」』]\s*(?:输入框|文本框|搜索框)\s*"
                   r"(?:中|内)?\s*(?:输入|填写|录入|填入)\s*[「『]([^」』]{0,40})[」』]")
_CLICK = re.compile(r"点击\s*(?:【([^】]{1,10})】|[「『]([^」』]{1,20})[」』])")
_OPEN = re.compile(r"(?:打开|进入|访问|前往)\s*[「『]([^」』]{1,20})[」』]?(?:页面|菜单)?")
_TEXT = re.compile(r'to_contain_text\("([^"]{1,80})"\)')
_VALUE = re.compile(r'_expect_value\(page,\s*"([^"]{1,20})",\s*"([^"]{0,40})"\)')
_URL = re.compile(r'to_have_url\(re\.compile\(r"([^"]{1,80})"\)\)')
# 结果集断言：`not_to_have_count(0)` 就是「表格非空」。这类断言占比不小（388 条稿
# 里 weak 类 181 条），早先执行层不认，整条用例都被判「需人工」白放着。
_ROWS = re.compile(r'not_to_have_count\(0\)')
# 任一文案可见：字段别名场景（同字段页面叫法不同），命中其一即过
_ANY = re.compile(r'_expect_any_text\(page,\s*"([^"]{1,24})"((?:,\s*"[^"]{1,24}")*)\)')


def _steps(text: str) -> list[str]:
    parts = re.split(r"\d+\s*[、.．]\s*", str(text or ""))
    return [p.strip().strip("。；;") for p in parts if p.strip()]


def _route_of(project: str, page: str) -> str:
    """页面菜单 → 真机路由（只认路由表，不按名字猜）。对不上回空串。"""
    from core.generator import expect_ground as eg
    return eg._locate(page, eg._routes(project))


def _asserts(expect: str, module: str = "", steps: list[str] | None = None
             ) -> list[tuple[str, str, str]]:
    """预期 → [(类型, a, b)]；有一句翻不出就返回空（=需人工）。

    module / step 必须传：断言链里有依赖模块与配对步骤的分支（借步骤里的控件名、
    按模块取表格证据）。以前这里裸调 `_deterministic(s)`，同一句话在审计里判
    「可判定」、在分诊里判「翻不出」，两套口径打架（实测字典页 3 句全被误判）。
    """
    out = []
    steps = steps or []
    for i, s in enumerate(split_expect(expect)):
        code, kind, _ = rules._deterministic(
            s, module=module, step=steps[i] if i < len(steps) else "")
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
        m = _ANY.search(code)
        if m:
            alts = [m.group(1)] + re.findall(r'"([^"]{1,24})"', m.group(2) or "")
            out.append(("any", "|".join(alts), ""))
            continue
        if _ROWS.search(code):
            out.append(("rows", "", ""))
            continue
        m = _TEXT.search(code)
        if m:
            out.append(("text", m.group(1), ""))
            continue
    return out


def triage(cases: list[dict], project: str, allow_write: bool = False) -> list[dict]:
    """每条用例判三态。返回 [{case, state, reason, route, acts, asserts, kind}]。

    `allow_write` 决定写类用例算「可执行」还是「需人工」：默认关，因为写类要
    走 teardown（自建数据打标识→跑完删掉），没开就在执行层拦下，绝不为了
    「跑得多」而在环境里留脏数据。
    """
    out = []
    for case in cases or []:
        page = str(case.get("页面菜单") or case.get("模块") or "")
        steps = _steps(case.get("测试步骤"))
        asserts = _asserts(case.get("预期结果"),
                           module=str(case.get("模块") or ""), steps=steps)
        acts = []
        bad = ""
        for si, s in enumerate(steps):
            m = _FILL.search(s)
            if m:
                acts.append(("fill", m.group(1), m.group(2), si))
                continue
            m = _CLICK.search(s)
            if m:
                acts.append(("click", m.group(1) or m.group(2), "", si))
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
        elif _NOAUTH.search("".join(str(case.get(k) or "") for k in
                                    ("用例标题", "测试步骤", "预期结果"))):
            state, reason = "需人工", "需未登录/独立会话（当前会话带登录态）"
        else:
            # 写类判据看标题+步骤：「保存后被转义」这类写操作标题写了、步骤未必写
            is_write = bool(WRITE_HINT.search("".join(
                str(case.get(k) or "") for k in ("用例标题", "测试步骤"))))
            if is_write and not allow_write:
                state, reason = "需人工", "写类用例（未开 --write，避免留脏数据）"
            else:
                state, reason = "可执行", ""
        out.append({"case": case, "state": state, "reason": reason,
                    "route": route, "acts": acts, "asserts": asserts,
                    "kind": "write" if WRITE_HINT.search(
                        "".join(str(case.get(k) or "") for k in
                                ("用例标题", "测试步骤"))) else "read"})
    return out


# 填值：优先在**当前可见弹窗**内找，且 label 用精确匹配——页面常驻同名输入框
# （查询区的「菜单名称」与弹窗里的「菜单名称」），先到先得会把值填到查询区。
_SET_JS = ("((f,v)=>{const vis=e=>{const r=e.getBoundingClientRect();"
           "return !!e.getClientRects().length&&r.width>2;};"
           "const norm=x=>String(x||'').replace(/\\s+/g,'');"
           "const dlg=[...document.querySelectorAll('[role=dialog],[class*=modal]')].filter(vis).pop();"
           "const pick=(root)=>{const q=[...root.querySelectorAll('input,textarea')].filter(vis);"
           "const near=e=>String((e.closest('[class*=form-item],[class*=form__item]')"
           "||e.parentElement||{}).innerText||'');"
           "return q.find(e=>norm(e.placeholder||'')===norm(f))"
           "||q.find(e=>norm(e.getAttribute('aria-label'))===norm(f))"
           "||q.find(e=>norm((e.labels&&e.labels[0]&&e.labels[0].innerText)||'')===norm(f))"
           "||q.find(e=>norm(near(e))===norm(f))"
           "||q.find(e=>near(e).indexOf(f)>=0)"
           "||q.find(e=>norm(e.id||'').indexOf(norm(f))>=0)"
           "||q.find(e=>norm(e.name||'').indexOf(norm(f))>=0);};"
           # 有弹窗就只在弹窗里找：退到全文档会命中查询区的同名字段，
           # 填进去后断言从弹窗读、永远读到空值（真机实测踩过）。
           "const hit=dlg?pick(dlg):pick(document);"
           "if(!hit)return 'no-field';"
           "const proto=hit.tagName==='TEXTAREA'?window.HTMLTextAreaElement:window.HTMLInputElement;"
           "const set=Object.getOwnPropertyDescriptor(proto.prototype,'value').set;"
           "set.call(hit,v);for(const t of ['input','change','blur'])"
           "hit.dispatchEvent(new Event(t,{bubbles:true}));return 'ok';})")
# 点击：优先**最内层**匹配节点，再冒泡到最近的 button/a —— 以前取 candidates 的
# 最后一个，遇到列表末尾的隐藏项就点空（实测「查询」按钮点 3 次全 no-effect）。
# 文案去空白比对（按钮常渲染成「查 询」），并兜 title / aria-label。
_CLICK_TEXT_JS = ("((t)=>{const vis=e=>{const r=e.getBoundingClientRect();"
                  "return !!e.getClientRects().length&&r.width>2&&r.height>2;};"
                  "const norm=x=>String(x||'').replace(/\\s+/g,'').replace(/\\u00a0/g,'');"
                  "const all=[...document.querySelectorAll('button,[role=button],a,"
                  "[class*=btn],span,div,li,i')].filter(e=>vis(e)"
                  "&&(norm(e.innerText)===norm(t)||e.getAttribute('title')===t"
                  "||e.getAttribute('aria-label')===t));"
                  "if(!all.length)return 'no-el';"
                  "const deep=all.find(e=>!all.some(o=>o!==e&&e.contains(o)))||all[0];"
                  "const el=deep.closest('button,[role=button],a,[class*=btn]')||deep;"
                  "for(const k of ['pointerdown','mousedown','pointerup','mouseup','click'])"
                  "el.dispatchEvent(new MouseEvent(k,{bubbles:true,cancelable:true}));"
                  "return 'ok';})(%s)")
_HAS_TEXT_JS = "document.body.innerText.indexOf(%s)>=0"
# 取值：作用域必须跟 _SET_JS 一致（先可见弹窗、再全文档）。以前这里全文档取第一个，
# 页面查询区有个同名字段，于是「弹窗里填完、读到查询区的空框」，正常用例被判 FAIL
# （真机实测：字典新增弹窗「字典名称」填了值，读回是空串）。
_FIELD_VAL_JS = ("(()=>{const vis=e=>{const r=e.getBoundingClientRect();"
                 "return !!e.getClientRects().length&&r.width>2;};"
                 "const norm=x=>String(x||'').replace(/\\s+/g,'');"
                 "const f=%s;"
                 "const near=e=>String((e.closest('[class*=form-item],[class*=form__item]')"
                 "||e.parentElement||{}).innerText||'');"
                 "const pick=(root)=>{const q=[...root.querySelectorAll('input,textarea')].filter(vis);"
                 "return q.find(e=>norm(e.placeholder||'').indexOf(norm(f))>=0)"
                 "||q.find(e=>near(e).indexOf(f)>=0);};"
                 "const dlg=[...document.querySelectorAll('[role=dialog],[class*=modal]')].filter(vis).pop();"
                 "const hit=(dlg&&pick(dlg))||pick(document);"
                 "return hit?String(hit.value):'__no__';})()")


# 按钮同义词：用例写的是需求稿的叫法，真机常换一个（实测「点击【查询】」而真机
# 按钮叫「搜索」，整批用例卡在第一步）。这不是猜业务——全是通用交互动词，
# 换任何项目都成立。命中别名时**必须回写说明**，让评审看到「用例文案与真机不符」，
# 而不是悄悄点过去了当没事。
_ALIAS = (
    ("查询", "搜索", "检索", "查找", "筛选"),
    ("新增", "新建", "添加", "创建"),
    ("保存", "提交", "确定", "确认"),
    ("删除", "移除"),
    ("修改", "编辑", "更新"),
    ("导出", "下载"),
    ("重置", "清空", "恢复默认"),
    ("详情", "查看", "查看详情"),
    ("关闭", "取消", "返回"),
)


def alias_of(text: str) -> list[str]:
    """同义词表里除自己以外的候选（按表内顺序）。"""
    for group in _ALIAS:
        if text in group:
            return [w for w in group if w != text]
    return []


def _click_any(sid: str, text: str) -> tuple[bool, str]:
    """点按钮，失败时按同义词兜底。返回 (是否点到, 实际点到的文案)。"""
    if _ev(sid, _CLICK_TEXT_JS % json.dumps(text, ensure_ascii=False)) == "ok":
        return True, text
    for alt in alias_of(text):
        if _ev(sid, _CLICK_TEXT_JS % json.dumps(alt, ensure_ascii=False)) == "ok":
            return True, alt
    return False, ""


def _ev(sid: str, js: str):
    from core.ui import recon_bsk_dialog as D
    return D._retry_eval(sid, js, rounds=3)


def _check_one(sid: str, assert_: tuple) -> tuple[str, str]:
    """验一条预期，返回 ('' | FAIL | 需人工, 说明)。"""
    kind, a, b = assert_
    if kind == "rows":
        n = _ev(sid, ("(()=>{const vis=e=>{const r=e.getBoundingClientRect();"
                      "return !!e.getClientRects().length&&r.height>1;};"
                      "return [...document.querySelectorAll('table tbody tr,[class*=row]')]"
                      ".filter(e=>vis(e)&&String(e.innerText||'').trim()).length;})()"))
        if not isinstance(n, int) or n <= 0:
            return "FAIL", "结果集为空（表格无数据行）"
        return "", ""
    if kind == "any":
        body = _ev(sid, "document.body.innerText") or ""
        if not isinstance(body, str):
            return "需人工", "取页面正文失败"
        for alt in str(a).split("|"):
            if alt and alt in body:
                return "", ""
        return "FAIL", "页面上没有以下任一文案：%s" % "、".join(str(a).split("|")[:3])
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
        if str(got) == "__no__":
            return "需人工", "控件「%s」定位不到（无法取值）" % a
        if str(got) != str(b):
            return "FAIL", "「%s」取值 %r≠%r" % (a, str(got)[:20], str(b)[:20])
    return "", ""


def _run_one(sid: str, item: dict, base: str) -> tuple[str, str]:
    """跑一条，返回 (PASS/FAIL/需人工/环境问题, 说明)。

    **步骤与预期交错执行**：预期第 i 句只在第 i 步做完后立刻验。以前是全部
    步骤跑完再统一验断言——「查询区输入框默认为空」这种预期，等填完值再验永远
    FAIL（实测把正常用例判成失败），而且步骤与预期本来就该一一对应。
    """
    from core.ui import recon_bsk as B
    nav = B._nav(sid, base + item["route"])
    if nav.get("error"):
        return "环境问题", "打不开 %s：%s" % (item["route"], str(nav["error"])[:60])
    time.sleep(1.2)
    notes: list[str] = []
    asserts = list(enumerate(item["asserts"]))
    # 页面打开后先验第 0 条预期（「进入页面就该成立」那类，如「输入框默认为空」）。
    while asserts and asserts[0][0] == 0:
        _, one = asserts.pop(0)
        state, why = _check_one(sid, one)
        if state:
            return state, why
    # 预期序号与**动作序号**（不是步骤序号）对齐：第 i 条预期在「第 i-1 个动作」
    # 做完后验。早先用步骤序号比较，遇到「有步骤没动作」（进入页面、查看列表）就
    # 错位——真机实测：填完「字典名称」立刻跑去验它，此时值还没写进去，判 FAIL。
    for pos, act in enumerate(item["acts"]):
        kind, a, b, si = act
        if kind == "fill":
            back = ""
            for attempt in range(2):
                got = _ev(sid, "%s(%s,%s)" % (_SET_JS, json.dumps(a, ensure_ascii=False),
                                              json.dumps(b, ensure_ascii=False)))
                if got != "ok":
                    return "需人工", "控件「%s」定位不到" % a
                back = _ev(sid, _FIELD_VAL_JS % json.dumps(a, ensure_ascii=False))
                if str(back) == str(b):
                    break
                time.sleep(0.6)               # 弹窗动画/联动渲染，重试一次
            if str(back) != str(b):
                return "需人工", "控件「%s」填值未生效（回读 %r）" % (a, str(back)[:12])
        else:
            hit, used = _click_any(sid, a)
            if not hit:
                return "需人工", "按钮/入口「%s」找不到" % a
            if used != a:
                notes.append("用例写「%s」，真机为「%s」" % (a, used))
            time.sleep(1.2)                   # 弹窗/面板动画：0.8s 时容器还取不到
        # 该动作对应的预期（含前面没等到动作的）现在可以验了
        while asserts and asserts[0][0] - 1 <= pos:
            _, one = asserts.pop(0)
            state, why = _check_one(sid, one)
            if state:
                return state, ("；".join(notes) + "；" if notes else "") + why
    for _, one in asserts:                    # 剩下的预期（步骤比预期少时兜底）
        state, why = _check_one(sid, one)
        if state:
            return state, ("；".join(notes) + "；" if notes else "") + why
    return "PASS", "；".join(notes)


def run(items: list[dict], project: str, base: str, limit: int = 20,
        verbose: bool = True) -> list[dict]:
    """只执行 state=可执行 的用例；返回带结果的行。"""
    from core.ui import bsk_lifecycle as lc
    from core.ui import recon_bsk as B
    import core.run_teardown as td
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
        for idx, item in enumerate(todo):
            marks: list[str] = []
            if item.get("kind") == "write":
                # 写类必做：先给自建数据打唯一标识，跑完才能按标识删回来。
                # 预期里同样的值要跟着换，否则断言拿原值比、必假失败。
                old_acts = list(item["acts"])
                item["acts"], marks = td.stamp(old_acts, idx)
                if marks:
                    item["asserts"] = td.remap_asserts(
                        item["asserts"], old_acts, item["acts"])
            state, why = _run_one(sid, item, base)
            if marks:
                clean, detail = td.cleanup(sid, marks)
                item["cleanup"] = detail
                if not clean:
                    # 恢复失败不能吞：报告要显式列出脏数据标识，下次跑批才不会
                    # 把残留当基线（静默失败比留脏数据更糟）
                    why = (why + " | " + detail).strip(" |")
                elif verbose:
                    print("         还原：%s" % detail)
            item["result"] = state
            item["why"] = why
            done.append(item)
            if verbose:
                print("  %-6s %s %s" % (state, item["case"].get("用例标题", "")[:34], why))
    finally:
        lc.stop_session(B._run, sid)
    return done
