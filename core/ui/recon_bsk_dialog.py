"""BSK 侦察的证据补采：页面正文快照 + 弹窗字段（全自动，零业务词）。

为什么单独一层：page_evidence 的证据闸只认 `data/kb/selectors/<项目>/*.html`，
BSK 链路此前只落 json 表 + png 截图——「页面查无此词」判据拿不到新采文本；
弹窗字段按需渲染（v-if，关着时 DOM 里根本没有），整页快照永远采不到。

三条通用机制（不认任何业务词，任何项目直接复用，**不需要人参与**）：
① 正文快照与弹窗探针合并成**一次** evaluate（协议往返是主要耗时）；
② 弹窗自动开：snapshot 产出 `@eN` ref（aria 树），按**通用动作词**（新增/编辑…，
   与 playwright 链路同一套触发词）挑触发按钮 ref，走官方 `step --action click`
   通道点开弹窗（`--until-visible` 等弹窗出现），只读采 outerHTML，存
   `<route>.dialog.N.html`，Escape/reload 复原页面；没有触发按钮的页面直接跳过；
   daemon 禁止 evaluate 带副作用（document_changed 安全闸），点击必须走 ref
   记账的 step——这就是「不让人参与」的正确姿势。
③ 重试环自适应：首次 evaluate 零等待立即发，被安全闸拦住才退避 1s 重试。

任何环节失败静默跳过（返回已存份数），绝不拖垮主扫描。
"""
from __future__ import annotations

import json
import os
import re
import time

# 正文 + 可见弹窗，一次 evaluate 全拿回：{page: outerHTML, dlg: [可见弹窗 HTML]}
# 宽高阈值滤掉消息条/空容器。
_EXTRAS_JS = ("JSON.stringify((()=>{const ds=[...document.querySelectorAll("
              "'.el-dialog,.ant-modal,[role=dialog],[class*=modal],[class*=dialog]')];"
              "return {page:document.documentElement.outerHTML,"
              "dlg:ds.filter(d=>{const r=d.getBoundingClientRect();"
              "return r.width>80&&r.height>60;}).map(d=>d.outerHTML)};})())")
# 弹窗触发按钮的通用动作词（与 playwright 链路 _capture_dialogs 同一套）
_TRIGGER_RE = re.compile(r"新增|新建|添加|编辑|修改")
_TRIGGER_WORDS = ("新增", "新建", "添加", "编辑", "修改")

# 条件弹窗变体扫掠（通用模式：管理后台弹窗几乎都有「类型」联动字段，切换类型
# 才渲染出别的字段）。切弹窗内第一个下拉逐选项重采，**不点保存**，Escape 复原
# ——全程无脏数据。el-select 靠 mousedown 开启（click 派发无效，实测），所以
# 开下拉走 daemon 可信点击；选项条目响应 click，用 JS 派发即可。
_SEL_SEL = ".el-dialog .el-select, .el-dialog [role=combobox]"
_OPTS_JS = ("JSON.stringify([...document.querySelectorAll("
            "'.el-select-dropdown__item,[role=option]')]"
            ".filter(el=>{const r=el.getBoundingClientRect();return r.width>2&&r.height>2;})"
            ".map(el=>String(el.innerText||'').trim())"
            ".filter(t=>t&&t.length<=20).slice(0,6))")
_CLICK_OPT_JS = ("((k)=>{const vis=el=>{const r=el.getBoundingClientRect();"
                 "return r.width>2&&r.height>2;};"
                 "const items=[...document.querySelectorAll("
                 "'.el-select-dropdown__item,[role=option]')].filter(vis);"
                 "const el=items[k];if(!el)return 'no-option';"
                 "for (const t of ['mousedown','mouseup','click'])"
                 "el.dispatchEvent(new MouseEvent(t,{bubbles:true}));"
                 "return 'ok';})(%d)")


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


def _kb_dir(project: str) -> str:
    from core.ui import page_evidence as _ev, selector_map
    d = os.path.join(_ev.ROOT, selector_map.safe_project(project))
    os.makedirs(d, exist_ok=True)
    return d


def _save_dialog(kb: str, fname: str, idx: int, text: str) -> int:
    if not text or len(text) < 30:
        return 0
    try:
        with open(os.path.join(kb, f"{fname}.dialog.{idx}.html"), "w",
                  encoding="utf-8") as fh:
            fh.write(text)
        return 1
    except OSError:
        return 0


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
            htmls.extend(_sweep_variants(sid))  # 弹窗还开着 → 现在扫条件变体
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


def _sweep_variants(sid: str) -> list[str]:
    """切弹窗内第一个下拉的选项，每个变体重采一份弹窗 HTML（≤3 份，不保存）。

    零业务词：只认「弹窗里第一个 select 形控件 + 可见 option」这个跨框架形态。
    切换只改未提交的表单状态，Escape/reload 复原，页面无脏数据。
    """
    if not _trusted_click(sid, _SEL_SEL):
        return []
    time.sleep(0.8)                             # 下拉弹层动画
    opts = _retry_eval(sid, _OPTS_JS)
    try:
        opts = json.loads(opts) if isinstance(opts, str) else (opts or [])
    except Exception:                           # noqa: BLE001
        opts = []
    out: list[str] = []
    seen: set[str] = set()
    for k in range(min(len(opts or []), 3)):
        clicked = _retry_eval(sid, _CLICK_OPT_JS % k)
        if not (isinstance(clicked, str) and clicked == "ok"):
            continue
        time.sleep(0.8)                         # 条件字段 v-if 渲染
        probe = _retry_eval(sid, _EXTRAS_JS, rounds=3)
        for h in _dlg_of(probe):
            if h not in seen:
                seen.add(h)
                out.append(h)
        # 重开下拉准备切下一个选项
        _trusted_click(sid, _SEL_SEL)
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
        try:
            with open(os.path.join(kb, f"{fname}.html"), "w", encoding="utf-8") as fh:
                fh.write(page)
        except OSError:
            pass
    # ② 弹窗：页面里已开的直接采；没有且有触发按钮才走全自动 snapshot→ref→step
    #    （变体扫掠在 _open_dialogs 内、弹窗未关时做——关了就切不了类型下拉）
    htmls = _dlg_of(extras)
    if not htmls and may_dialog:
        htmls = _open_dialogs(sid)
    saved = 0
    for html in htmls[:6]:
        saved += _save_dialog(kb, fname, saved + 1, html)
    if saved:
        from core.ui import recon_bsk as B
        try:
            B._run(["reload", "--session", sid], timeout=60)   # 关弹窗复原页面
        except Exception:                       # noqa: BLE001
            pass
    return saved
