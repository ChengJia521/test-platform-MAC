"""执行层用的浏览器脚本（纯字符串常量，无逻辑）。

单独成文件的原因：`run_bsk` 是执行流程，逻辑行数已贴近 400 行上限；这些脚本
本身是「怎么在页面上找到控件」的实现细节，与流程无关，放这里两边都清爽。

所有脚本都是 IIFE，返回值直接给 Python 用（'ok' / 'no-field' / 字符串值 / 布尔）。
两条作用域纪律：
① **有弹窗就只在弹窗里找**——页面查询区常有同名字段，退到全文档会填错地方
   （真机实测：新增弹窗填了值，断言读回空串）。
② **同源 iframe 也算页面**——壳系统常把业务页塞进 iframe，只在主文档找会得到
   「页面上没有这个控件」的假结论。跨域 iframe 读不到（浏览安全限制），这种情况
   由调用方判「需人工」，绝不假装采到了。
"""

from __future__ import annotations

# 同源文档集合（含嵌套 iframe）：与侦察侧共用同一份实现，口径只有一个
from core.ui.doc_scope import DOCS_JS as _DOCS_JS

# 跨域 iframe 个数：读不到内容（同源策略），用来把「没找到」和「读不到」分开报。
# 混成一个「页面上没有这个控件」，会让人以为是需求写错/控件改名，方向全错。
_CROSS_FRAMES_JS = ("(()=>{" + _DOCS_JS +
                    "return document.querySelectorAll('iframe,frame').length"
                    "-(DOCS.length-1);})()")

# 字段容器定位：所有脚本（写值/回读/类型判定/选项点选）共用这一份。
# 先找**字段容器**（form-item）而不是 input：下拉/单选/上传的「可点区域」不是 input。
# `[class*=drawer]` 也认：抽屉与弹窗在交互上同类（遮罩 + 独立表单），不认它就会
# 去页面查询区找一个同名字段。逐个文档找，找到即停——弹窗与字段必须同文档，
# 后面 `dlg.contains(box)` 才有意义。
_BOX_JS = (_DOCS_JS +
           "const vis=e=>{const r=e.getBoundingClientRect();"
           "return !!e.getClientRects().length&&r.width>2;};"
           "const norm=x=>String(x||'').replace(/\\s+/g,'');"
           "const F=String(f||'');"
           "const dlgOf=(d)=>{const ds=[...d.querySelectorAll("
           "'[role=dialog],[class*=modal],[class*=drawer]')].filter(vis);"
           "return ds.length?ds[ds.length-1]:null;};"
           "const boxOf=(root)=>{const items=[...root.querySelectorAll("
           "'[class*=form-item],[class*=form__item]')].filter(vis);"
           "return items.find(el=>{const l=el.querySelector('[class*=__label]');"
           "return l&&norm(l.innerText)===norm(F);})"
           "||items.find(el=>norm(el.innerText||'').indexOf(norm(F))===0);};"
           "let box=null,dlg=null;"
           "for(const d of DOCS){const dg=dlgOf(d);const b=(dg&&boxOf(dg))||boxOf(d);"
           "if(b){box=b;dlg=dg;break;}}")

# 填值：定位口径与 _FIELD_KIND_JS / _FIELD_VAL_JS **完全一致**（同一个 _BOX_JS）。
# 以前三处各用一套找法：写值按 label 包含、回读按最近 form-item 的 innerText、
# 类型判定按控件形态——弹窗里 textarea 的容器 innerText 是空串，于是「写进去了、
# 回读说控件不存在」（真机实测：备注写成功、回读 __no__，白查半宿）。
# 写值的 setter 必须取元素**自己所在文档**的构造器：iframe 里的 input 与主文档
# 不是同一个原型链，用主窗口的 HTMLInputElement 会报 Illegal invocation。
_SET_JS = ("((f,v)=>{%s"
           "if(!box)return 'no-field';"
           "const hit=box.querySelector('textarea')||"
           "box.querySelector('input:not([type=hidden]):not([type=file])');"
           "if(!hit)return 'no-field';"
           "if(hit.readOnly)return 'need-picker';"   # 只读=弹层选值，写 value 无效
           "const W=hit.ownerDocument.defaultView||window;"
           "const proto=hit.tagName==='TEXTAREA'?W.HTMLTextAreaElement:W.HTMLInputElement;"
           "const set=Object.getOwnPropertyDescriptor(proto.prototype,'value').set;"
           "set.call(hit,v);"
           "for(const t of ['input','change','blur'])"
           "hit.dispatchEvent(new Event(t,{bubbles:true}));"
           "return 'ok';})(%%s,%%s)" % _BOX_JS)

# 点击：优先**最内层**匹配节点，再冒泡到最近的 button/a —— 以前取 candidates 的
# 最后一个，遇到列表末尾的隐藏项就点空（实测「查询」按钮点 3 次全 no-effect）。
# 文案去空白比对（按钮常渲染成「查 询」），并兜 title / aria-label。
_CLICK_TEXT_JS = ("((t)=>{" + _DOCS_JS +
                  "const vis=e=>{const r=e.getBoundingClientRect();"
                  "return !!e.getClientRects().length&&r.width>2&&r.height>2;};"
                  "const norm=x=>String(x||'').replace(/\\s+/g,'').replace(/\\u00a0/g,'');"
                  "const all=DOCS.flatMap(d=>[...d.querySelectorAll('button,[role=button],a,"
                  "[class*=btn],span,div,li,i')]).filter(e=>vis(e)"
                  "&&(norm(e.innerText)===norm(t)||e.getAttribute('title')===t"
                  "||e.getAttribute('aria-label')===t));"
                  "if(!all.length)return 'no-el';"
                  "const deep=all.find(e=>!all.some(o=>o!==e&&e.contains(o)))||all[0];"
                  "const el=deep.closest('button,[role=button],a,[class*=btn]')||deep;"
                  "for(const k of ['pointerdown','mousedown','pointerup','mouseup','click'])"
                  "el.dispatchEvent(new MouseEvent(k,{bubbles:true,cancelable:true}));"
                  "return 'ok';})(%s)")

# 文案是否可见：正文可能在 iframe 里，只查主文档会漏判（用例判 FAIL 而页面明明有）
_HAS_TEXT_JS = ("(()=>{" + _DOCS_JS +
                "const t=%s;return DOCS.some(d=>{try{"
                "return String((d.body&&d.body.innerText)||'').indexOf(t)>=0;"
                "}catch(e){return false;}});})()")

# 取值：有值取控件 value；没有（下拉/单选）就取字段容器的显示文本。
# 返回 '__no__' 才代表「字段不存在」，空串代表「存在但没值」——两者不能混。
_FIELD_VAL_JS = ("((f)=>{%s"
                 "if(!box)return '__no__';"
                 "const i=box.querySelector('textarea')||"
                 "box.querySelector('input:not([type=hidden]):not([type=file])');"
                 "if(i&&String(i.value||'')!=='')return String(i.value);"
                 "return String(box.innerText||'').replace(/\\s+/g,'')||'';})(%%s)" % _BOX_JS)

# ── 控件类型分派（弹窗字段规则各不同，执行时必须按类型走） ───────────────────
# 返回 `类型|作用域`：作用域只有 dlg / page 两种。为什么必须带：写类用例要求
# 弹窗已开，但弹窗没开时按字段名去全文档找，会命中页面顶部的**查询条件**同名
# 输入框，值填进查询区、保存永远点不着（真机实测：列表页新增弹窗没渲染完，
# 同名字段的值填进了页面查询区）。带作用域才能在执行层一刀拦住。
_FIELD_KIND_JS = ("((f)=>{%s"
                  "if(!box)return 'no-field';"
                  "const sc=k=>k+((dlg&&dlg.contains(box))?'|dlg':'|page');"
                  "const q=s=>!!box.querySelector(s);"
                  "if(q('input[type=file],[class*=upload]'))return sc('upload');"
                  "if(q('[role=radiogroup],input[type=radio]'))return sc('radio');"
                  "if(q('input[type=checkbox],[class*=checkbox]'))return sc('checkbox');"
                  "if(q('[role=combobox],[class*=select__wrapper],[class*=select__trigger]'))return sc('select');"
                  "if(q('textarea'))return sc('textarea');"
                  "if(q('input[type=number],[class*=input-number]'))return sc('number');"
                  "const i=box.querySelector('input');"
                  "if(i&&i.readOnly)return sc('picker');"   # 只读框=点开弹层选值（日期/级联）
                  "return sc(i?'text':'unknown');})(%%s)" % _BOX_JS)

# 点开选择器/日期弹层：点容器里的可点区域，不写值。
_OPEN_FIELD_JS = ("((f)=>{%s"
                  "if(!box)return 'no-field';"
                  "const w=box.querySelector('[role=combobox],[class*=select__wrapper],"
                  "[class*=select__trigger],input,textarea');"
                  "if(!w)return 'no-trigger';"
                  "for(const k of ['mousedown','mouseup','click'])"
                  "w.dispatchEvent(new MouseEvent(k,{bubbles:true,cancelable:true}));"
                  "return 'ok';})(%%s)" % _BOX_JS)

# 在**当前可见弹层**里按文本选一项（下拉/级联面板共用）。只认三个组件库的条目
# 类名 + ARIA option：泛匹配会把左侧导航的下拉项算进来，点一下换页（实测踩过）。
_OPT_SEL = (".u-select-dropdown__item,.el-select-dropdown__item,"
            ".ant-select-dropdown-menu-item,[role=option]")
_PICK_OPT_JS = (("((t)=>{" + _DOCS_JS +
                 "const vis=e=>{const r=e.getBoundingClientRect();"
                 "return !!e.getClientRects().length&&r.width>2&&r.height>2;};"
                 "const norm=x=>String(x||'').replace(/\\s+/g,'');"
                 "const items=DOCS.flatMap(d=>[...d.querySelectorAll('%s')]).filter(vis);"
                 "if(!items.length)return 'no-opt';"
                 "const hit=items.find(e=>norm(e.innerText)===norm(t))"
                 "||items.find(e=>norm(e.innerText).indexOf(norm(t))>=0);"
                 "if(!hit)return 'no-opt';"
                 "for(const k of ['mousedown','mouseup','click'])"
                 "hit.dispatchEvent(new MouseEvent(k,{bubbles:true,cancelable:true}));"
                 "return 'ok';})(%%s)") % _OPT_SEL)

# 表单校验反馈：字段下方的错误提示 + 全局提示条（toast/message/notification）。
# 这是「值被拒」的唯一可信信号——只读 body 会把错误提示当普通文字漏掉
# （实测：标识后缀不合格式，页面明明弹了提示，执行层却说「填值未生效」）。
_FORM_ERR_JS = ("(()=>{" + _DOCS_JS +
                "const vis=e=>{const r=e.getBoundingClientRect();"
                "return !!e.getClientRects().length&&r.height>0;};"
                "const pick=(sel)=>DOCS.flatMap(d=>[...d.querySelectorAll(sel)]).filter(vis)"
                ".map(e=>String(e.innerText||'').trim()).filter(t=>t&&t.length<120);"
                "const err=pick('[class*=form-item__error],[class*=form__error],"
                "[class*=error-tip],[class*=is-error] [class*=tip]');"
                "const toast=pick('[class*=message],[class*=toast],[class*=notification],"
                "[role=alert]');"
                "return JSON.stringify({err:err.slice(0,4),toast:toast.slice(0,3)});})()")

# 字段容器的当前显示文本（下拉/单选没有 value，只能读「选中的文案」来校验）
_BOX_TEXT_JS = ("((f)=>{%s"
                "return box?String(box.innerText||'').replace(/\\s+/g,''):'__no__';})(%%s)" % _BOX_JS)

# 在**字段容器内**按文案点单选/复选项。不能复用全局文本点击：列表页整行同名列
# 也在文档里，全局点会点到表格行上（实测点「启用」把列表筛选切了）。
_PICK_LABEL_JS = ("((f,t)=>{%s"
                  "if(!box)return 'no-field';"
                  "const els=[...box.querySelectorAll('label,span,div')].filter(e=>{"
                  "const r=e.getBoundingClientRect();"
                  "return !!e.getClientRects().length&&r.width>2;})"
                  ".filter(e=>norm(e.innerText)===norm(t));"
                  "const el=els.find(e=>!els.some(o=>o!==e&&e.contains(o)))||els[0];"
                  "if(!el)return 'no-opt';"
                  "for(const k of ['mousedown','mouseup','click'])"
                  "el.dispatchEvent(new MouseEvent(k,{bubbles:true,cancelable:true}));"
                  "return 'ok';})(%%s,%%s)" % _BOX_JS)
