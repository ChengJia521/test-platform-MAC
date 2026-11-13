"""BSK 侦察的证据补采：页面正文快照 + 弹窗字段（全自动，零业务词）。

为什么单独一层：page_evidence 的证据闸只认 `data/kb/selectors/<项目>/*.html`，
BSK 链路此前只落 json 表 + png 截图——「页面查无此词」判据拿不到新采文本；
弹窗字段按需渲染（v-if，关着时 DOM 里根本没有），整页快照永远采不到。

三条通用机制（不认任何业务词，任何项目直接复用，**不需要人参与**）：
① 正文快照与弹窗探针合并成**一次** evaluate（协议往返是主要耗时）；
② 弹窗自动开：snapshot 产出 `@eN` ref（aria 树），按**通用动作词**（新增/编辑…）
   挑触发按钮 ref，走官方 `step --action click` 点开（`--until-visible` 等出现），
   只读采 outerHTML 存 `<route>.dialog.N.html`，Escape/reload 复原；没有触发按钮
   的页面直接跳过。daemon 禁止 evaluate 带副作用，点击必须走 ref 记账的 step。
③ 重试环自适应：首次 evaluate 零等待立即发，被安全闸拦住才退避 1s 重试。

任何环节失败静默跳过（返回已存份数），绝不拖垮主扫描。
"""
from __future__ import annotations

import json
import os
import re
import time

from core.ui.doc_scope import DOCS_JS

# 正文 + 可见弹窗一次拿回：{page, dlg:[HTML], frames}。弹窗在 DOM 里 4 层嵌套，只留
# 最外层（没有祖先也在匹配集里）；同源 iframe 一起采，跨域数由 page_evidence 登记。
_EXTRAS_JS = ("JSON.stringify((()=>{" + DOCS_JS +
              "const ds=DOCS.flatMap(d=>[...d.querySelectorAll("
              "'.el-dialog,.ant-modal,[role=dialog],[class*=modal],[class*=dialog]')]"
              ".filter(d=>{const r=d.getBoundingClientRect();"
              "return r.width>80&&r.height>60;}));"
              "const top=ds.filter(d=>!ds.some(o=>o!==d&&o.contains(d)));"
              "return {page:document.documentElement.outerHTML,"
              "dlg:top.map(d=>d.outerHTML),"
              "frames:DOCS.length-1,"
              "frames_all:document.querySelectorAll('iframe,frame').length};})())")
# 弹窗触发按钮的通用动作词（与 playwright 链路 _capture_dialogs 同一套）
_TRIGGER_WORDS = ("新增", "新建", "添加", "编辑", "修改")
_TRIGGER_RE = re.compile("|".join(_TRIGGER_WORDS))

# 条件弹窗变体扫掠（通用模式：管理后台弹窗几乎都有「类型」联动字段，切换类型
# 才渲染出别的字段）。弹窗内**首组单选**与**首个下拉**逐项切换重采，**不点保存**，
# Escape 复原——全程无脏数据。作用域只认 ARIA 角色 `[role=dialog]`（Element/Ant/
# u-ui/原生全都有），框架类名仅兜底：换框架不用改代码。
# el-select 靠 mousedown 开启（click 派发无效，实测），所以开下拉走 daemon 可信
# 点击；单选/选项条目响应原生 click，JS 派发即可（不触发文档级副作用）。
_DLG_SCOPE = "[role=dialog]"
# 下拉触发器 + 选项：只认 ARIA 与**跨库通用**形态（u-ui / Element / Ant 的
# option 类名各异，所以用「dropdown 容器里的 item」这个共同结构兜底）。
# 旧写法只认 `.el-select`，遇到 u-ui（本机实测 u-select 50 处、el-select 0 处）
# 一个选项都取不到 —— 弹窗变体只落 1 份。
_SEL_SEL = ("%s [role=combobox], [role=dialog] .u-select__wrapper,"
            " .el-dialog .el-select, .el-dialog .el-select__wrapper" % _DLG_SCOPE)
# 作用域必须是**当前可见**的那个弹窗：页面上常驻多个隐藏弹窗（实测 10 个
# role=dialog），取第一个会落到没下拉的隐藏框里，白跑一趟（返回 no-trigger）。
_DLG_PICK = ("const vis=e=>{const r=e.getBoundingClientRect();"
             "return !!e.getClientRects().length&&r.width>60&&r.height>40;};"
             "const dlg=[...document.querySelectorAll('[role=dialog]')]"
             ".filter(vis).pop()||document;")
_OPEN_SEL_JS = (
    "(()=>{%s"
    "const w=dlg.querySelector('.u-select__wrapper,.el-select__wrapper,"
    ".ant-select-selector,[role=combobox]');"
    "if(!w)return 'no-trigger';"
    "for(const t of ['mousedown','mouseup','click'])"
    "w.dispatchEvent(new MouseEvent(t,{bubbles:true}));return 'ok';})()" % _DLG_PICK)
# 选项只认**三个组件库的具体条目类名 + ARIA option**（不再用「dropdown 里的 item」
# 这种泛匹配）：泛匹配会把左侧导航的下拉项也算进来，点一下就换页（实测 2 页跑成
# 6.5 分钟、还丢弹窗快照）。这几类类名本身只出现在选择器弹层里。
_OPT_SEL = (".u-select-dropdown__item,.el-select-dropdown__item,"
            ".ant-select-dropdown-menu-item,[role=option]")
_OPTS_JS = ("JSON.stringify([...document.querySelectorAll('%s')]"
            ".filter(el=>{const r=el.getBoundingClientRect();"
            "return !!el.getClientRects().length&&r.width>2&&r.height>2;})"
            ".map(el=>String(el.innerText||'').trim())"
            ".filter(t=>t&&t.length<=20).slice(0,6))" % _OPT_SEL)
_CLICK_OPT_JS = ("((k)=>{const vis=el=>{const r=el.getBoundingClientRect();"
                 "return !!el.getClientRects().length&&r.width>2&&r.height>2;};"
                 "const items=[...document.querySelectorAll('%s')].filter(vis);"
                 "const el=items[k];if(!el)return 'no-option';"
                 "for (const t of ['mousedown','mouseup','click'])"
                 "el.dispatchEvent(new MouseEvent(t,{bubbles:true}));"
                 "return 'ok';})(%%d)" % _OPT_SEL)
_RADIO_N_JS = ("(()=>{%s"
               "const g=dlg.querySelector('[role=radiogroup]');"
               "return g?g.querySelectorAll('input[type=radio]').length:0;})()" % _DLG_PICK)
_RADIO_CHECKED_JS = ("(()=>{%s"
                     "const g=dlg.querySelector('[role=radiogroup]');"
                     "if(!g)return -1;return [...g.querySelectorAll('input[type=radio]')]"
                     ".findIndex(r=>r.checked);})()" % _DLG_PICK)
_CLICK_RADIO_JS = ("((k)=>{%s"
                   "const g=dlg.querySelector('[role=radiogroup]');"
                   "if(!g)return 'no-group';"
                   "const r=[...g.querySelectorAll('input[type=radio]')][k];"
                   "if(!r)return 'no-radio';(r.closest('label')||r).click();return 'ok';})(%%d)"
                   % _DLG_PICK)
def _trusted_click(sid: str, sel: str) -> bool:
    """daemon 可信点击（context 每次现取）。选不到元素返回 False。"""
    from core.ui import recon_bsk as B
    ctx, _obs = B._ids(B._sync(sid))
    if not ctx:
        return False
    cp = B._run(["click", "--selector", sel, "--session", sid,
                 "--context", ctx, "--json"])
    out = B._json_of(cp)
    return cp.returncode == 0 and not out.get("error") and not out.get("code")


def has_trigger(table: dict) -> bool:
    """采集到的元素表里有没有弹窗触发按钮（没有就整段跳过，省一轮往返）。"""
    return any(any(w in str(v.get("name") or "") for w in _TRIGGER_WORDS)
               for v in (table or {}).values())


def _retry_eval(sid: str, expr: str, rounds: int = 4):
    """sync→evaluate：首试零等待，被安全闸拦（document_changed）才退避 1s。"""
    from core.ui import recon_bsk as B          # 惰性导入避免环
    for _ in range(rounds):
        synced = B._sync(sid)
        ctx, obs = B._ids(synced)
        if not ctx:
            time.sleep(1.0)
            continue
        raw, _err = B._evaluate(sid, expr, ctx, obs)
        if isinstance(raw, dict) and "reason" in raw:
            time.sleep(1.0)                     # 协议信封（document_changed 等）→ 重试
            continue
        return raw
    return None


def eval_once(sid: str, expr: str):
    """只执行一次，不重试。给**有副作用**的 JS 用（点击/写入）。

    `_retry_eval` 遇到 protocol 信封（document_changed）会重试，可那时脚本
    其实已经执行了——点击会再点一次，弹窗开出好几个，填进 A、读到 B（真机实测：
    字典新增弹窗填了值、断言读回空串，查了半宿）。副作用操作宁可按失败报，
    也不能盲目重试。
    """
    from core.ui import recon_bsk as B
    synced = B._sync(sid)
    ctx, obs = B._ids(synced)
    if not ctx:
        return None
    raw, _err = B._evaluate(sid, expr, ctx, obs)
    if isinstance(raw, dict) and "reason" in raw:
        return None                              # 结果没拿到，但脚本可能已执行
    return raw


def _kb_dir(project: str) -> str:
    from core.ui import page_evidence as _ev, selector_map
    d = os.path.join(_ev.ROOT, selector_map.safe_project(project))
    os.makedirs(d, exist_ok=True)
    return d


def _clear_dialogs(kb: str, fname: str, keep: int = 0) -> None:
    """清掉该路由上一轮**多余的**弹窗快照（本轮写几份留几份）。

    顺序要求：只在**本轮采到东西之后**才清——先清后采时，本轮失败会把上一轮的
    好证据一起删了（实测丢过一次）。
    """
    try:
        for name in os.listdir(kb):
            if not (name.startswith(fname + ".dialog.") and name.endswith(".html")):
                continue
            try:
                idx = int(name[len(fname) + 8:-5])
            except ValueError:
                continue
            if idx > keep:
                os.remove(os.path.join(kb, name))
    except OSError:
        pass


def _save_dialog(kb: str, fname: str, idx: int, text: str) -> int:
    if not text or len(text) < 30:
        return 0
    try:
        with open(os.path.join(kb, f"{fname}.dialog.{idx}.html"), "w",
                  encoding="utf-8") as fh:
            fh.write(text)
    except OSError:
        return 0
    # 同编号落字段规则（必填/长度/类型/选项/上传限制）：执行按类型填、造数按
    # 限制造值都要用；采完不落等于白采（同目录同编号，便于对账）。
    from core.ui import dialog_fields as _df
    _df.save_rules(kb, fname, idx, text)
    return 1


def _wait_trigger_ref(sid: str, tried: set) -> str:
    """轮询快照直到出现没点过的触发按钮 ref（SPA 挂载完才有按钮，取太早是空树）。

    最多 ~10s；超时回空串由调用方收尾。这是「等元素出现」而不是盲睡。
    """
    from core.ui import recon_bsk as B
    for _ in range(5):
        synced = B._sync(sid)
        ctx, obs = B._ids(synced)
        if ctx:
            cp = B._run(["snapshot", "--session", sid, "--context", ctx,
                         "--observation", obs, "--json"], timeout=120)
            text = str(B._json_of(cp).get("text") or "")
            for m in re.finditer(r'@(e\d+)\s+(?:button|menuitem|link)\s+"([^"]*)"', text):
                if m.group(1) not in tried and _TRIGGER_RE.search(m.group(2)):
                    return m.group(1)
        time.sleep(2.0)
    return ""


def _open_dialogs(sid: str) -> list[str]:
    """全自动开弹窗：snapshot 找触发按钮 ref → step 点击 → 只读采 outerHTML。"""
    from core.ui import recon_bsk as B
    htmls: list[str] = []
    tried: set[str] = set()
    for _round in range(3):                     # 一页最多开 3 个不同触发按钮
        ref = _wait_trigger_ref(sid, tried)
        if not ref:
            break
        tried.add(ref)
        synced = B._sync(sid)
        ctx, obs = B._ids(synced)
        args = ["step", "--session", sid, "--action", "click",
                "--params", json.dumps({"ref": "@" + ref}),
                "--until-visible", ".el-dialog", "--json"]
        if ctx:
            args += ["--context", ctx]
        if obs:
            args += ["--observation", obs]
        B._run(args, timeout=120)               # 失败（rc!=0）也不拦，下一轮再试
        probe = _retry_eval(sid, _EXTRAS_JS, rounds=3)
        got = _dlg_of(probe)
        if got:
            htmls.extend(got)
            htmls.extend(_sweep_variants(sid, got))  # 弹窗还开着 → 现在扫条件变体
        esc = B._run(["step", "--session", sid, "--action", "press",
                      "--params", json.dumps({"key": "Escape"}), "--json"],
                     timeout=60)
        if B._json_of(esc).get("code"):
            B._run(["reload", "--session", sid], timeout=60)
            time.sleep(1.5)
        time.sleep(0.8)
    return htmls


def _dlg_of(extras) -> list[str]:
    if isinstance(extras, str) and extras.startswith("{"):
        try:
            return [h for h in (json.loads(extras).get("dlg") or []) if h]
        except Exception:                       # noqa: BLE001
            return []
    if isinstance(extras, dict):
        return [h for h in (extras.get("dlg") or []) if h]
    return []


def _fp(html: str) -> str:
    """弹窗结构指纹：字段标签 + 控件个数 + 控件取值/选中态。

    忽略随机 id / 行内样式（实测 u-id-xxx 每次渲染都变，全文比对会把同一状态
    采成多份）；但**必须**带上取值与选中态——「同一组字段、只是下拉选的值不同」
    也是一份有效变体（实测用户弹窗 4 个变体被旧指纹合并成 1 份）。
    """
    labs = re.findall(r'form-item__label[^>]*>(.*?)</label>', html, re.S)
    text = "|".join(re.sub(r"<[^>]+>", "", x).strip() for x in labs)
    vals = re.findall(r'value="([^"]{0,24})"', html)
    # 选中项的**文本**也要进指纹：u-ui 这类选择器把选中值放在 span 里，不写进
    # value 属性 —— 只比 value 会把「换了选项」判成没变（实测 3 个取值被合成 1 份）。
    picked = re.findall(r'class="[^"]*(?:selected|checked|chosen)[^"]*"[^>]*>'
                        r'([^<]{1,24})<', html)
    picked = [p.strip() for p in picked if p.strip()]
    return "%s#%d#%d#%s#%s" % (text, html.count("<input"), html.count("is-checked"),
                               "|".join(vals[:6]), "|".join(picked[:6]))


def _grab(sid: str, seen: set) -> list[str]:
    """采一次当前弹窗 HTML，只回结构不同（指纹没出现过）的。"""
    out: list[str] = []
    for h in _dlg_of(_retry_eval(sid, _EXTRAS_JS, rounds=3)):
        fp = _fp(h)
        if fp not in seen:
            seen.add(fp)
            out.append(h)
    return out


def _sweep_radios(sid: str, seen: set) -> list[str]:
    """弹窗内首组单选逐项点选重采：类型联动字段（v-if）只有切过去才渲染。

    零业务词：只认 `[role=dialog] [role=radiogroup] input[type=radio]` 形态。
    点的是包裹 label（等同用户点击），只改未提交表单状态，Escape 复原。
    点完**回读选中项**校验（读不回就重试）——不校验会把「没切换」当「没变体」。
    """
    n = _retry_eval(sid, _RADIO_N_JS, rounds=4)
    out: list[str] = []
    if not isinstance(n, int) or n < 2:
        return out
    for k in range(min(n, 4)):                  # 单选组选项一般 ≤4，防异常膨胀
        ok = False
        for _ in range(3):                      # 点完回读校验，最多试 3 次
            if _retry_eval(sid, _CLICK_RADIO_JS % k) != "ok":
                time.sleep(0.4)
                continue
            time.sleep(0.8)                     # 联动字段渲染
            if _retry_eval(sid, _RADIO_CHECKED_JS) == k:
                ok = True
                break
        if ok:
            out += _grab(sid, seen)
    return out


def _sweep_variants(sid: str, seed=()) -> list[str]:
    """切弹窗内首组单选 + 第一个下拉的选项，每个变体重采一份弹窗 HTML（不保存）。

    零业务词：只认「radio group」「select 形控件 + 可见 option」两种跨框架形态。
    切换只改未提交的表单状态，Escape/reload 复原，页面无脏数据。
    seed = 本弹窗已采的基线 HTML（同状态不重复采）。
    """
    seen: set = {_fp(h) for h in seed}
    out = _sweep_radios(sid, seen)              # 类型/分组单选：字段增减的主因
    # 开下拉：JS 派发（跨库通用，u-ui/Element 都吃 mousedown）；个别库只认真实
    # 事件时退回 daemon 可信点击（同一 trigger 选择器）。
    if _retry_eval(sid, _OPEN_SEL_JS) != "ok" and not _trusted_click(sid, _SEL_SEL):
        return out
    time.sleep(0.8)                             # 下拉弹层动画
    opts = _retry_eval(sid, _OPTS_JS)
    try:
        opts = json.loads(opts) if isinstance(opts, str) else (opts or [])
    except Exception:                           # noqa: BLE001
        opts = []
    for k in range(min(len(opts or []), 3)):
        clicked = _retry_eval(sid, _CLICK_OPT_JS % k)
        if not (isinstance(clicked, str) and clicked == "ok"):
            continue
        time.sleep(0.8)                         # 条件字段 v-if 渲染
        out += _grab(sid, seen)
        # 重开下拉准备切下一个选项
        _retry_eval(sid, _OPEN_SEL_JS)             # 重开下拉准备切下一个选项
        time.sleep(0.6)
    return out


def collect_extras(sid: str, project: str, path: str,
                   may_dialog: bool = True) -> int:
    """页面正文快照 + 弹窗字段采集，返回存下的弹窗份数（失败静默）。"""
    try:
        kb = _kb_dir(project)
    except Exception:                           # noqa: BLE001
        return 0
    fname = (path.strip("/") or "index").replace("/", "-")
    extras = _retry_eval(sid, _EXTRAS_JS)
    page = None
    if isinstance(extras, str) and extras.startswith("{"):
        try:
            extras = json.loads(extras)         # evaluate 回的是 JSON 文本
        except Exception:                       # noqa: BLE001
            extras = {}
    if isinstance(extras, dict):
        page = extras.get("page")
    if isinstance(page, str) and len(page) > 200:
        from core.ui import page_evidence as _ev
        fr = extras if isinstance(extras, dict) else {}
        _ev.save_page(kb, fname, page, int(fr.get("frames") or 0),
                      int(fr.get("frames_all") or 0))
    # ② 弹窗：页面里已开的直接采；没有且有触发按钮才走全自动 snapshot→ref→step
    #    （变体扫掠在 _open_dialogs 内、弹窗未关时做——关了就切不了类型下拉）
    htmls = _dlg_of(extras)
    if not htmls and may_dialog:
        htmls = _open_dialogs(sid)
    saved = 0
    seen: set = set()
    for html in htmls:
        fp = _fp(html)
        if fp in seen:                          # 新增/编辑弹窗同结构：只留一份
            continue
        seen.add(fp)
        saved += _save_dialog(kb, fname, saved + 1, html)
        if saved >= 8:                          # 弹窗×(类型单选+下拉变体)，留 8 份
            break
    if saved:
        _clear_dialogs(kb, fname, keep=saved)   # 采到了才清旧：本轮失败不能删旧证据
        from core.ui import recon_bsk as B
        try:
            B._run(["reload", "--session", sid], timeout=60)   # 关弹窗复原页面
        except Exception:                       # noqa: BLE001
            pass
    # ③ 页签 / 分页补采：只在切过去那一刻才渲染的面板与第 2 页数据，不采就永远
    #    查无此词。只点只读不提交，失败静默（补采不拖垮主扫描）。
    try:
        from core.ui import recon_bsk_views as _vw
        _vw.sweep(sid, kb, fname)
    except Exception:                           # noqa: BLE001
        pass
    return saved
