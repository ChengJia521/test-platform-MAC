"""执行层填值：按控件类型分派（弹窗字段规则各不同，不能一律当文本框写）。

为什么单独一层：`_SET_JS` 只会「找到 input 就写 value」。真机弹窗里 177 个字段
有 50% 不是文本框——下拉 51、日期选值 9、单选 7、复选 8、上传 6、富文本 7。
一律写 value 的后果是：要么填不进去（报「控件定位不到」，看着像用例错），
要么把值写进隐藏 input、保存时被校验拦下，而执行层读不到那条提示。

这里只做一件事：先问控件是什么类型，再按类型走动作，最后**回读校验**。
判据全是控件形态（跨库），不认业务词；认不出的类型老实判「需人工」，
绝不猜着填——填错比不填更坏（会污染环境、还会把用例判成假失败）。
"""
from __future__ import annotations

import json
import time

from core.run_js import (_BOX_TEXT_JS, _CROSS_FRAMES_JS, _FIELD_KIND_JS,
                         _FIELD_VAL_JS, _FORM_ERR_JS, _OPEN_FIELD_JS,
                         _PICK_LABEL_JS, _PICK_OPT_JS, _SET_JS)


def _ev(sid: str, js: str):
    from core.ui import recon_bsk_dialog as D
    return D._retry_eval(sid, js, rounds=3)


def _once(sid: str, js: str):
    """有副作用的动作（点开下拉/点选项/写值）只执行一次，绝不重试。"""
    from core.ui import recon_bsk_dialog as D
    return D.eval_once(sid, js)


def _js(v) -> str:
    return json.dumps(v, ensure_ascii=False)


def form_errs(sid: str) -> str:
    """读表单校验提示 / 全局提示条。返回去重后的文案（最多 3 条，截 80 字）。

    以前判断「值有没有被拒」只看正文里有没有某个词，页面弹的 toast 是浮层、
    文案还带格式要求，正文里根本没有——于是把「被拒」当「填值未生效」报，
    定位方向全错（实测标识后缀不合格式，白查半宿）。
    """
    raw = _ev(sid, _FORM_ERR_JS)
    try:
        data = json.loads(raw) if isinstance(raw, str) else (raw or {})
    except (TypeError, ValueError):
        return ""
    msgs = [str(x).strip() for x in (data.get("err") or []) + (data.get("toast") or [])
            if str(x).strip()]
    seen: list[str] = []
    for m in msgs:
        if m not in seen:
            seen.append(m)
    return "；".join(seen[:3])[:90]


def _ok_text(sid: str, name: str, value: str) -> tuple[str, str]:
    """纯文本类：写值 → **以回读为准**。

    为什么不看写入的返回值：daemon 检测到文档变化时会丢结果、返回 None（协议
    信封），但脚本其实已经执行了；反过来返回 'ok' 也不代表组件收下了值（受控
    组件可能立刻用自己的 state 覆盖）。只有回读是真相。
    重试是幂等的：写的还是同一个字段同一个值，写两次不会多出一条数据。
    """
    back = ""
    for _ in range(3):
        # 注意：_SET_JS 自带 (f,v) 占位符，直接 % 代入；再套一层 "%s(...)" 会把
        # 占位符吃掉、生成不带引号的 JS（SyntaxError，白跑一轮）。
        got = _once(sid, _SET_JS % (_js(name), _js(value)))
        if got == "no-field":
            return "需人工", "控件「%s」定位不到" % name
        if got == "need-picker":
            return "需人工", "「%s」是只读框（弹层选值），不能直接写" % name
        back = _ev(sid, _FIELD_VAL_JS % _js(name))
        if str(back) == str(value):
            return "", ""
        time.sleep(0.8)                       # 联动/重渲染，晚一拍再读
    err = form_errs(sid)
    if err:
        return "需人工", "「%s」写入被校验拒绝：%s" % (name, err)
    return "需人工", "控件「%s」填值未生效（回读 %r）" % (name, str(back)[:12])


def _ok_pick(sid: str, name: str, value: str, label: bool) -> tuple[str, str]:
    """选择类（下拉 / 单选 / 复选）：打开容器 → 按文案点选项 → 回读显示文案。"""
    if not label:
        if _once(sid, _OPEN_FIELD_JS % _js(name)) != "ok":
            return "需人工", "「%s」下拉打不开（控件结构未知）" % name
        time.sleep(0.8)                       # 下拉弹层动画
    hit = _once(sid, (_PICK_LABEL_JS if label else _PICK_OPT_JS) %
                ((_js(name), _js(value)) if label else (_js(value),)))
    if hit != "ok":
        err = form_errs(sid)
        return "需人工", "「%s」里没有可选项「%s」%s" % (
            name, value, ("（页面提示：%s）" % err) if err else "")
    time.sleep(0.6)
    shown = _ev(sid, _BOX_TEXT_JS % _js(name))
    if str(shown).replace(" ", "").find(str(value).replace(" ", "")) < 0:
        return "需人工", "「%s」选完后显示 %r≠%r" % (name, str(shown)[:16], value[:16])
    return "", ""


def fill_field(sid: str, name: str, value: str,
               need_dialog: bool = False) -> tuple[str, str]:
    """填一个字段。返回 ('', 备注) 表示成功；返回 (需人工, 原因) 表示没填成。

    `need_dialog`：写类用例置 True——字段必须落在**已打开的弹窗/抽屉**里。
    弹窗没开时按字段名全文档找会命中页面顶部的查询条件同名框，值填错地方、
    保存永远点不着（真机实测：列表页新增弹窗没渲染完，值填进了页面查询区）。
    """
    kind = str(_ev(sid, _FIELD_KIND_JS % _js(name)) or "").strip()
    kind, _, where = kind.partition("|")
    if not kind or kind in ("no-field", "None"):
        # 跨域 iframe 里的控件读不到（同源策略）。必须与「真没有」分开报：
        # 报成「页面上没有」会让人以为是需求写错或控件改名，白查一轮。
        cross = _ev(sid, _CROSS_FRAMES_JS)
        if isinstance(cross, int) and cross > 0:
            return "需人工", ("控件「%s」读不到：页面有 %d 个跨域 iframe，"
                            "其中内容无法读取，需人工确认" % (name, cross))
        return "需人工", "控件「%s」定位不到（页面上没有这个表单字段）" % name
    if need_dialog and where != "dlg":
        return "需人工", "「%s」只在页面查询区找到，弹窗未打开（未写入，避免填错位置）" % name
    if kind == "upload":
        return "需人工", "「%s」是上传控件，需人工准备合规文件（格式/大小以弹窗说明为准）" % name
    if kind == "picker":
        # 只读输入框 = 点开面板选值（日期/时间/级联/树选），盲写 value 必失败
        return "需人工", "「%s」是弹层选值控件（日期/级联/树选），需人工指定" % name
    if kind == "unknown":
        return "需人工", "「%s」是复合控件（富文本/组合器），无标准输入口" % name
    if kind in ("select", "radio", "checkbox"):
        return _ok_pick(sid, name, value, label=(kind != "select"))
    return _ok_text(sid, name, value)
