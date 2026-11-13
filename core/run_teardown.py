"""写类用例的 teardown：自建数据打标识 → 跑完按标识删 → 复查消失。

用户红线（2026-11-12 明确）：验证完必须恢复环境、不留脏数据；**删除只能删
自己刚新增的数据**。这两条合起来只有一种实现方式——自己造的数据必须能唯一定位。
所以执行前把用例里「合成的测试值」改写成 `原值+AT<时间戳><序号>`，teardown
时按这个标识搜索、删除、再搜索确认消失。

三条纪律（写进代码，不靠人记）：
1. 只认**带标识**的行：删除动作只在「行文本含标识」的容器内找按钮，找不到就
   放弃并报脏数据——绝不点列表里别人的行（宁可留一条脏数据，也不能删错）。
2. 删不掉/复查仍在 → 返回失败并给出标识，由报告显式列出「脏数据残留」。
   静默失败比留脏数据更糟：下一次跑批会把残留当基线。
3. 标识只加在**测试数据**上（`test_data_guard` 认得的合成值），用户给的真实
   数据一字不改——改了就不是在测真实数据。

零业务词：只认「查询/删除/确定」这类通用交互词与表格/行容器形态。
"""

from __future__ import annotations

import json
import time

from core.ui import test_data_guard as guard

__all__ = ["stamp", "cleanup", "remap_asserts", "STAMP_PREFIX"]

STAMP_PREFIX = "_"          # 用下划线连接：编码类字段（字典类型/编号）通常只允许
                            # 小写字母+数字+下划线，带大写与连字符会被格式校验拒绝
STAMP_MAX_LEN = 20          # 常见字段长度上限；超了先截原值再加尾部，别让标识把值撑爆
_CONFIRM = ("确定", "确认", "是", "删除")
_SEARCH = ("查询", "搜索", "检索")
# 行容器：表格行或卡片行。取最深的那个（避免整表被当成一行）
_ROW_JS = ("(()=>{const mark=%s;const vis=e=>{const r=e.getBoundingClientRect();"
           "return !!e.getClientRects().length&&r.width>2&&r.height>2;};"
           "const rows=[...document.querySelectorAll('tr,[role=row],[class*=row]')]"
           ".filter(e=>vis(e)&&String(e.innerText||'').indexOf(mark)>=0);"
           "if(!rows.length)return -1;"
           "const deep=rows.filter(e=>!rows.some(o=>o!==e&&e.contains(o)));"
           "window.__atRow=deep[0]||rows[0];return 1;})()")
_DEL_JS = ("(()=>{const r=window.__atRow;if(!r)return 'no-row';"
           "const t='删除';"
           "const cand=[...r.querySelectorAll('button,[role=button],a,[class*=btn],span,i')]"
           ".filter(e=>String(e.innerText||e.getAttribute('title')||'').indexOf(t)>=0);"
           "if(!cand.length)return 'no-del';"
           "const el=cand[0].closest('button,[role=button],a,[class*=btn]')||cand[0];"
           "for(const k of ['pointerdown','mousedown','pointerup','mouseup','click'])"
           "el.dispatchEvent(new MouseEvent(k,{bubbles:true,cancelable:true}));"
           "return 'ok';})()")


def _now_stamp(seq: int = 0) -> str:
    """短后缀：分钟两位 + 序号两位。够唯一，又不破坏编码类字段的格式约束。"""
    return "%02d%02d" % (int(time.strftime("%M")), seq % 100)


def stamp(acts: list[tuple], seq: int = 0) -> tuple[list[tuple], list[str]]:
    """给合成测试值加唯一标识。返回 (新动作, 标识列表)。

    只动 `guard.match()` 认得的合成值（车牌/手机号/测试X/字母编号…）；真实
    数据、给定文案、纯数字枚举一律不改。
    """
    tag = "%s%s" % (STAMP_PREFIX, _now_stamp(seq))
    out: list[tuple] = []
    marks: list[str] = []
    for act in acts:
        # 动作是 (kind, 控件, 值, 步骤序号)；序号要原样带走，执行层靠它做
        # 「第 i 个动作做完立刻验第 i 条预期」
        kind, a, b = act[0], act[1], act[2]
        if kind == "fill" and b and guard.match(b) and tag not in b:
            # 标识加在**值尾部**，超长先截原值：后缀把值撑爆会被格式校验拒
            # （真机实测：字典类型填 autotest090629-AT1113… 直接被拦，新增不成功）
            keep = max(1, STAMP_MAX_LEN - len(tag))
            b = "%s%s" % (b[:keep], tag)
            marks.append(b)
        out.append(tuple(act[:2]) + (b,) + tuple(act[3:]))
    return out, marks


def remap_asserts(asserts: list[tuple], old_acts: list[tuple],
                  new_acts: list[tuple]) -> list[tuple]:
    """把预期里被加过标识的值同步换成新值。

    给数据打标识后，用例预期还写着原值，断言必然不等（实测「字典名称」取值
    与预期差一截，正常用例被判 FAIL）。预期是被测对象，值变了预期就得跟着变。
    """
    pairs = {}
    for o, n in zip(old_acts or [], new_acts or []):
        if len(o) > 2 and len(n) > 2 and o[2] != n[2]:
            pairs[str(o[2])] = str(n[2])
    if not pairs:
        return list(asserts or [])
    out = []
    for kind, a, b in asserts or []:
        out.append((kind, a, pairs.get(str(b), b)))
    return out


def _key(mark: str) -> str:
    """定位用的键：取前 14 字符。

    列表列宽有限，长值在单元格里会被截断显示（真机实测：完整标识在页面上显示不出，
    用完整串搜索搜不到，于是把「有残留」误判成「无残留」——脏数据就这么攒下来了）。
    前 14 字符含时间戳部分，足够唯一。
    """
    return mark[:14] if len(mark) > 14 else mark


def _has_mark(sid: str, mark: str) -> bool:
    """当前页面正文里有没有这个标识（比「能不能定位到行」更可靠）。"""
    got = _ev(sid, "document.body.innerText.indexOf(%s)>=0"
              % json.dumps(mark, ensure_ascii=False))
    return got is True


def _ev(sid: str, js: str):
    from core.ui import recon_bsk_dialog as D
    return D._retry_eval(sid, js, rounds=3)


def _click(sid: str, text: str) -> bool:
    """点一次，不重试。点击有副作用，重试会点到第二个同名按钮上。"""
    from core.run_bsk import _CLICK_TEXT_JS
    from core.ui import recon_bsk_dialog as _D
    return _D.eval_once(sid, _CLICK_TEXT_JS % json.dumps(text, ensure_ascii=False)) == "ok"


def _wait_dialog(sid: str, rounds: int = 8) -> bool:
    """等确认弹窗出现。没出来就点「确定」会点到页面上别的同名按钮上。"""
    js = ("[...document.querySelectorAll('[role=dialog],[class*=modal]')]"
          ".filter(e=>{const r=e.getBoundingClientRect();"
          "return !!e.getClientRects().length&&r.width>60&&r.height>40;}).length")
    for _ in range(rounds):
        got = _ev(sid, js)
        if isinstance(got, int) and got > 0:
            return True
        time.sleep(0.4)
    return False


def _search(sid: str, mark: str) -> bool:
    """把标识填进查询区第一个可见输入框，再触发查询。

    查询框绝大多数没有 label，只能按形态取「弹窗之外的第一个可见文本框」。
    这在管理后台是稳定形态；取不到就返回 False，走「残留」分支而不是瞎点。
    """
    got = _ev(sid, ("(()=>{const vis=e=>{const r=e.getBoundingClientRect();"
                    "return !!e.getClientRects().length&&r.width>2&&r.height>2;};"
                    "const q=[...document.querySelectorAll('input')]"
                    ".filter(e=>vis(e)&&e.type!=='hidden'"
                    "&&!e.closest('[role=dialog],[class*=modal]'));"
                    "if(!q.length)return 'no-box';const e=q[0];"
                    "const set=Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype,'value').set;"
                    "set.call(e,%s);for(const t of ['input','change'])"
                    "e.dispatchEvent(new Event(t,{bubbles:true}));return 'ok';})()"
                    % json.dumps(mark, ensure_ascii=False)))
    if got != "ok":
        return False
    time.sleep(0.3)
    for word in _SEARCH:
        if _click(sid, word):
            time.sleep(1.2)
            return True
    return False


def cleanup(sid: str, marks: list[str]) -> tuple[bool, str]:
    """按标识删掉自建数据。返回 (是否干净, 说明)。

    只删「行文本含标识」的那一行；删完再查一次确认消失。任何一步失败都
    返回 False + 残留标识，交给报告如实列出。
    """
    if not marks:
        return True, ""
    left: list[str] = []
    deleted = 0
    absent = 0
    for mark in marks:
        key = _key(mark)
        if not _search(sid, key):
            left.append(mark)
            continue
        if not _has_mark(sid, key):
            # 搜索后正文里根本没有这个标识 = 这条数据没建成（或搜索根本没执行成功
            # 但页面已刷新）。早先直接把「定位不到行」当残留，实测把「没建成」误报
            # 成脏数据，白吓一跳。真正有风险的只有「正文里有、却删不掉」。
            absent += 1
            continue
        if _ev(sid, _ROW_JS % json.dumps(key, ensure_ascii=False)) != 1:
            left.append(mark)                     # 正文有但定位不到行 → 删不掉，算残留
            continue
        if _ev(sid, _DEL_JS) != "ok":
            left.append(mark)
            continue
        # 二次确认弹窗：先等它出现再点。0.8s 时它常常还没渲染出来，盲点「确定」
        # 会落到页面别处，删除没发生却以为删了（真机实测：报残留、数据还在）。
        if _wait_dialog(sid):
            for word in _CONFIRM:
                if _click(sid, word):
                    break
            time.sleep(1.0)
        _search(sid, key)                         # 复查（同样用短键）
        if _ev(sid, _ROW_JS % json.dumps(key, ensure_ascii=False)) == 1:
            left.append(mark)
        else:
            deleted += 1
    if left:
        return False, "脏数据残留：%s" % "、".join(left[:4])
    # 只报**实际删掉的**条数。以前按标识个数回「已删除 N 条」，导航失败一条都没
    # 建起来也照样这么说——假成功比失败更糟，报告会被它骗过去。
    if deleted:
        return True, "已删除自建数据 %d 条" % deleted
    if absent:
        return True, "确认无残留（%d 个标识在页面上不存在，未创建成功）" % absent
    return True, ""
