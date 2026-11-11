"""自定义下拉容器的**唯一**枚举实现（两个侦察后端共用一份 JS）。

为什么抽出来（2026-11-11 真机教训）：容器判定最初写在主采集脚本里，BSK 后端
另写了一份「按快照里的 combobox 角色找下拉」——结果同一批页面用 BSK 重采后枚举
全部归零（本项目是 `div.u-select`，快照里根本没有 combobox 角色）。两份实现必然
漂移，所以这里做成一份：playwright 通过 `__CONT_LIST__` 注入主采集脚本，BSK 直接
evaluate 同一份，两边拿到的序位/名字/占位文本必然一致。

关键设计：**`dom_seq`**。表里的条目会被 `build_table` 按保留优先级重排，条目顺序
不等于页面顺序，所以「第 N 个下拉」不能按表序对。「下拉在文档里是第几个」才是
两侧都能复现的同一事实——它随条目一起落表，采集侧据此把枚举挂回正确的字段上。
打标记 `data-bsk-cont` 只是为让 `bsk click --selector` 点到同一个元素。

零业务词：只认容器结构（选择器 / 占位文本 / class 命名），与具体系统无关。
"""

from __future__ import annotations

CONT_LIST_JS = r"""
(els) => {
  const norm = (s) => String(s || '').replace(/\s+/g, ' ').trim();
  const txt = (el) => norm((el && (el.innerText || el.textContent)) || '');
  const vis = (el) => {
    try {
      if (!el.getClientRects().length) return false;
      const st = getComputedStyle(el);
      if (st.visibility === 'hidden' || st.display === 'none') return false;
      if (st.opacity === '0') return false;
      const r = el.getBoundingClientRect();
      return r.width > 2 && r.height > 2;
    } catch (e) { return false; }
  };
  const classOf = (el) => {
    const toks = String(el.className || '').split(/\s+/).filter(Boolean);
    const biz = toks.find((t) => /__/.test(t) && !/^(u-|el-|ant-|uni-|is-)/.test(t));
    return biz || toks.find((t) => !/^(u-|el-|ant-|uni-|is-)/.test(t)) || toks[0] || '';
  };
  // 容器自身的字段名：先在**本控件所属的表单项**里取标签，再退到兄弟节点扫描。
  // 只扫兄弟节点会抢到上一个表单项的标题（真机实测：状态下拉被命名成上方的
  // 「手机号码」，枚举值于是挂到了别的字段上——这种错配会直接写出错断言）。
  // 「表单项」只认类名含 form-item 的通用结构，不认业务词。
  const nearLabel = (el) => {
    let item = null;
    try { item = el.closest('[class*="form-item"],[class*="form__item"]'); }
    catch (e) { item = null; }
    if (item) {
      for (const lab of item.querySelectorAll('label,[class*="label"]')) {
        if (lab.contains(el)) continue;
        const t = txt(lab);
        if (t && t.length <= 20) return t;
      }
    }
    let node = el;
    for (let i = 0; node && i < 5; i++) {
      let sib = node.previousElementSibling;
      for (let j = 0; sib && j < 3; j++, sib = sib.previousElementSibling) {
        if (/^(label|th|td)$/i.test(sib.tagName)
            || /label/i.test(String(sib.className || ''))) {
          const t = txt(sib);
          if (t && t.length <= 20) return t;
        }
      }
      const kid = node.querySelector && node.querySelector(
        'label,.u-form-item__label,.el-form-item__label,th,td');
      if (kid && !kid.contains(el)) {
        const t = txt(kid);
        if (t && t.length <= 20) return t;
      }
      node = node.parentElement;
    }
    return '';
  };
  const PH_SEL = '.u-select__placeholder,.el-select__placeholder,'
    + '.ant-select-selection-placeholder,[class*="placeholder"]';
  const out = [];
  let seq = 0;
  for (const el of els) {
    if (!vis(el)) continue;
    if (el.querySelector('select')) continue;   // 原生 select 不走这条路
    const inner = el.querySelector('input,textarea,[placeholder]');
    if (!inner) continue;                       // 没有输入位/占位层的不当下拉
    const lab = nearLabel(el);
    // 占位文本优先取容器里画出来的那层：uView 的内层 input 常没有 placeholder 属性。
    const phEl = el.querySelector(PH_SEL);
    const ph = norm(phEl
      ? (phEl.getAttribute && phEl.getAttribute('placeholder')) || txt(phEl)
      : (inner.getAttribute && inner.getAttribute('placeholder')));
    const cn = String(el.className || '');
    const inp = el.querySelector('input');
    el.setAttribute('data-bsk-cont', String(seq));
    out.push({
      tag: el.tagName.toLowerCase(),
      role: 'select-container',
      name: (lab || ph || classOf(el)).slice(0, 80),
      label: lab.slice(0, 40),
      placeholder: ph.slice(0, 60),
      cls: classOf(el).slice(0, 60),
      dom_seq: seq,
      // 控件自己声明「我展开的弹层是哪个」——ARIA 标准关联。采集侧点开后用它
      // 校验读到的弹层是不是这个字段的，防止弹层串位把别的字段枚举写进来。
      ctl: (inp && inp.getAttribute && inp.getAttribute('aria-controls')) || '',
      panel: /u-select/.test(cn) ? 'u-select'
        : /el-select/.test(cn) ? 'el-select'
        : /ant-select/.test(cn) ? 'ant-select' : '',
    });
    seq++;
  }
  return out;
}
"""
