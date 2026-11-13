"""执行层用的浏览器脚本（纯字符串常量，无逻辑）。

单独成文件的原因：`run_bsk` 是执行流程，逻辑行数已贴近 400 行上限；这些脚本
本身是「怎么在页面上找到控件」的实现细节，与流程无关，放这里两边都清爽。

所有脚本都是 IIFE，返回值直接给 Python 用（'ok' / 'no-field' / 字符串值 / 布尔）。
作用域纪律：**有弹窗就只在弹窗里找**——页面查询区常有同名字段，退到全文档会
填错地方（真机实测：字典新增弹窗填了值，断言读回空串）。
"""

from __future__ import annotations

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
           # 找到后给容器打标：同一个弹窗在 DOM 里是两层嵌套（u-modal-dialog 套
           # role=dialog），填和读各 `.pop()` 一次可能落到不同层，读回就成了空。
           "document.querySelectorAll('[data-at-scope]').forEach(e=>e.removeAttribute('data-at-scope'));"
           "if(dlg)dlg.setAttribute('data-at-scope','1');"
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
                 # 优先用填值时打过标的那个容器（同一层），没有再退回可见弹窗
                 "const tagged=document.querySelector('[data-at-scope]');"
                 "const dlg=tagged||[...document.querySelectorAll('[role=dialog],[class*=modal]')].filter(vis).pop();"
                 "const hit=(dlg&&pick(dlg))||pick(document);"
                 "return hit?String(hit.value):'__no__';})()")


