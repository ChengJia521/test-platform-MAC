"""侦察用的浏览器内采集脚本：把页面元素清单抓成原始 JSON。

这段 JS 近 300 行，与建表规则放一起会顶破单文件 ≤300 行的约定；压表在
`recon_collect`。脚本里的 `__CONT_SEL__` 是自定义下拉容器的占位符，由调用方用
同一份常量替换（主采集与选项采集必须一致，否则点不开同一批容器）。
采集范围：可点/可填/有角色的元素；`li` 也要，后台菜单项常是裸 `<li>`。
"""

from __future__ import annotations

RAW_JS = r"""
(ROOTS) => {
  const SEL = 'button,a,input,select,textarea,li,label,[role],[contenteditable]';
  const norm = (s) => String(s || '').replace(/\s+/g, ' ').trim();
  const txt = (el) => norm(el.innerText || el.textContent || '');
  const shown = (el) => {
    try {
      if (!el.getClientRects().length) return false;
      const st = getComputedStyle(el);
      if (st.visibility === 'hidden' || st.display === 'none') return false;
      if (st.opacity === '0') return false;
      const r = el.getBoundingClientRect();
      return r.width > 2 && r.height > 2;
    } catch (e) { return false; }
  };
  const roleOf = (el) => {
    const r = norm(el.getAttribute('role')).toLowerCase();
    if (r) return r;
    const tag = el.tagName.toLowerCase();
    const type = norm(el.getAttribute('type')).toLowerCase();
    if (tag === 'button') return 'button';
    if (tag === 'select') return 'combobox';
    if (tag === 'textarea') return 'textbox';
    if (tag === 'a') return el.hasAttribute('href') ? 'link' : 'generic';
    if (tag === 'li') return 'listitem';
    if (tag === 'label') return 'generic';
    if (tag === 'input') {
      if (type === 'checkbox') return 'checkbox';
      if (type === 'radio') return 'radio';
      if (type === 'submit' || type === 'button' || type === 'reset') return 'button';
      if (type === 'file') return 'button';
      if (type === 'search') return 'searchbox';
      if (type === 'password') return 'textbox';
      return 'textbox';
    }
    return 'generic';
  };
  const labelOf = (el) => {
    const labs = el.labels ? Array.from(el.labels) : [];
    if (labs.length) return norm(labs.map((x) => txt(x)).join(' '));
    const box = el.closest ? el.closest('label') : null;
    if (box) return txt(box);
    // 后台系统最常见的写法：<label>字段名</label><input>，两者没有 for/id 关联，
    // el.labels 取不到，只能看紧邻的前一个兄弟。用例里写的正是那个字段名，
    // 所以这一条决定了字段能不能被查到。
    const prev = el.previousElementSibling;
    if (prev && prev.tagName.toLowerCase() === 'label') return txt(prev);
    return '';
  };
  const nameOf = (el, role) => {
    const aria = norm(el.getAttribute('aria-label'));
    if (aria) return aria;
    const by = norm(el.getAttribute('aria-labelledby'));
    if (by) {
      const parts = by.split(/\s+/).map((id) => {
        const ref = document.getElementById(id);
        return ref ? txt(ref) : '';
      });
      const joined = norm(parts.join(' '));
      if (joined) return joined;
    }
    const lab = labelOf(el);
    if (lab) return lab;
    const ph = norm(el.getAttribute('placeholder'));
    if (ph) return ph;
    const t = norm(el.getAttribute('title')) || norm(el.getAttribute('alt'));
    if (t) return t;
    const text = txt(el);
    if (text) return text;
    if (role === 'button') return norm(el.value);
    return '';
  };
  // ROOTS 传选择器串时只在这个弹层/面板里采（触发式采集用）；不传=整页。
  const scope = (ROOTS && String(ROOTS).trim())
    ? Array.from(document.querySelectorAll(String(ROOTS))) : null;
  const all = (sel) => scope
    ? scope.flatMap((r) => Array.from(r.querySelectorAll(sel)))
    : Array.from(document.querySelectorAll(sel));
  const classOf = (el) => {
    const toks = String(el.className || '').split(/\s+/).filter(Boolean);
    // 项目专属的 BEM 类（plate-field__color）比框架类（u-select）更值得记：
    // 同页可能有多个 u-select，靠框架类区分不了是哪个字段。
    const biz = toks.find((t) => /__/.test(t) && !/^(u-|el-|ant-|uni-|is-)/.test(t));
    return biz || toks.find((t) => !/^(u-|el-|ant-|uni-|is-)/.test(t)) || toks[0] || '';
  };
  // 纯图标按钮（🔍 这类无文本无 aria-label 的 button/a）：get_by_role 按名字
  // 永远找不到它。按序找「显示名」并记下来源，供人工复核改名。
  const iconName = (el) => {
    const t = norm(el.getAttribute('title')) || norm(el.getAttribute('data-tip'))
        || norm(el.getAttribute('data-tooltip'));
    if (t) return [t, 'title'];
    const aria = norm(el.getAttribute('aria-label'));
    if (aria) return [aria, 'aria'];
    const desc = norm(el.getAttribute('aria-describedby'));
    if (desc) {
      const d = document.getElementById(desc.split(/\s+/)[0]);
      if (d && txt(d)) return [txt(d), 'describedby'];
    }
    const nodes = [el].concat(Array.from(el.querySelectorAll('i,span,svg,use,img')));
    for (const n of nodes) {
      const cls = String((n.getAttribute && n.getAttribute('class')) || '');
      for (const tk of cls.split(/\s+/)) {
        if (/icon|glyph/i.test(tk)
            && !/^(u-icon|el-icon|anticon|iconfont|icon)$/.test(tk) && tk.length <= 30) {
          return [tk, 'class'];
        }
      }
      const href = (n.getAttribute && (n.getAttribute('xlink:href')
          || n.getAttribute('href'))) || '';
      if (/icon/i.test(href)) return [href.replace(/^#/, ''), 'class'];
    }
    const p = el.parentElement;
    if (p) {
      for (const n of p.childNodes) {
        if (n === el) continue;
        const t2 = (n.nodeType === 3) ? norm(n.textContent)
          : (n.tagName && !/^(svg|i|img|use)$/i.test(n.tagName)) ? txt(n) : '';
        if (t2 && t2.length <= 12) return [t2, 'sibling'];
      }
    }
    const c = classOf(el);
    if (c && !/^(u-|el-|ant-|is-)/.test(c)) return [c, 'class-btn'];
    return null;
  };
  // uView 给控件发的 id（u-id-5653-35）每次刷新都换前缀，写进表里=下次必失效；
  // 只有「稳定 id」（人手写的 tab-track / hold 这类）才配当定位依据（2026-10-27 实测：
  // 生成时 u-id-8837-35，执行时变成 u-id-5653-35，fill 干等 30 秒）。
  const stableId = (el) => {
    const v = norm(el.id);
    if (!v || /^(u-id-|u-\d)/.test(v)) return '';
    return v;
  };
  const out = [];
  for (const el of all(SEL)) {
    if (!shown(el)) continue;
    const role = roleOf(el);
    const tag = el.tagName.toLowerCase();
    // 图标按钮：完全没文本的 button/a/[role=button]，记 kind=name_src 供复核，
    // 运行时 _click_named 用 title/aria/class 的 CSS 定位点它。
    if ((tag === 'button' || tag === 'a'
         || norm(el.getAttribute('role')).toLowerCase() === 'button') && !txt(el)) {
      const ic = iconName(el);
      if (ic) {
        out.push({
          tag: tag,
          role: role === 'generic' ? 'button' : role,
          name: ic[0].slice(0, 80),
          kind: 'icon-btn',
          name_src: ic[1],
          cls: classOf(el).slice(0, 60),
          title: norm(el.getAttribute('title')).slice(0, 60),
          aria_label: norm(el.getAttribute('aria-label')).slice(0, 60),
        });
        continue;
      }
    }
    // 表单控件约束（2026-11-11 新增）：maxlength/required/pattern/min/max/step 是
    // 「值级深探」的关键——生成器据此自动造边界值、把「长度/格式/范围」类校验从
    // 【待确认】降级成可判定预期。只给 input/textarea/select，其余控件留空（_entry 过滤空值）。
    const fAttrs = {};
    if (tag === 'input' || tag === 'textarea' || tag === 'select') {
      if (tag === 'input') fAttrs.input_type = norm(el.getAttribute('type')).toLowerCase().slice(0, 20);
      for (const [k, lim] of [['maxlength', 12], ['pattern', 80], ['min', 40], ['max', 40], ['step', 20]])
        fAttrs[k] = norm(el.getAttribute(k)).slice(0, lim);
      if (el.hasAttribute('required')) fAttrs.required = '1';
    }
    out.push({tag: tag, role: role, name: nameOf(el, role).slice(0, 80),
      label: labelOf(el).slice(0, 40),
      placeholder: norm(el.getAttribute('placeholder')).slice(0, 60),
      id: stableId(el), name_attr: norm(el.getAttribute('name')).slice(0, 60),
      aria_label: norm(el.getAttribute('aria-label')).slice(0, 60),
      href: norm(el.getAttribute('href')).slice(0, 120), ...fAttrs});
  }
  // 表格列头（字段级断言的出处；真机上列头是动态渲染的，PRD 常常不写全）。
  // 单字过滤：日期选择器的「日一二三四五六」也是 th，混进来会把星期当列名。
  for (const el of all('th,[role=columnheader]')) {
    const nm = txt(el).replace(/\s+/g, ' ').slice(0, 40);
    if (nm.length >= 2 && nm.length <= 20) out.push({tag: 'th', role: 'columnheader', name: nm, kind: 'column'});
  }
  // 仅有动态 id、没有任何可读名字的控件：绝不能生成 [id="u-id-…"]（下次刷新必失效），
  // 打上 kind=dyn-id-only 让 Python 侧记账，生成时这类字段只能落 TODO 喊人补定位器。
  for (const el of all('input,select,textarea,button')) {
    const v = norm(el.id);
    if (!v || !/^(u-id-|u-\d)/.test(v)) continue;
    if (nameOf(el, roleOf(el))) continue;      // 有名字的已走常规采集，id 只是备选
    out.push({tag: el.tagName.toLowerCase(), role: 'generic',
              name: '', kind: 'dyn-id-only', dyn: v.slice(0, 40)});
  }
  // 文件选择入口（批量上传的「点击或拖拽文件到此区域上传」）：input[type=file] 本身
  // 藏着，可见的是外层 u-upload 触发区。收录为 kind=file-entry，生成时点完触发区
  // 就走 set_input_files（不真点开系统文件框）。
  for (const fi of all('input[type=file]')) {
    let host = fi;
    for (let i = 0; host && i < 5; i++) {
      const cn = String(host.className || '');
      if (host !== fi && shown(host)
          && (/u-upload|upload|el-upload|ant-upload/.test(cn)
              || norm(host.getAttribute('role')).toLowerCase() === 'button')) break;
      host = host.parentElement;
    }
    const scope2 = (host && host !== fi) ? host : fi;
    const img = scope2.querySelector && scope2.querySelector('img[alt]');
    const nm = norm(img && img.getAttribute('alt')) || txt(scope2).slice(0, 20)
      || norm(fi.getAttribute('name')) || '文件选择';
    out.push({tag: (host && host !== fi) ? host.tagName.toLowerCase() : 'input',
      role: 'button', name: nm.slice(0, 80), kind: 'file-entry', file: '1',
      cls: classOf(scope2).slice(0, 60),
      accept: norm(fi.getAttribute('accept')).slice(0, 60)});
  }
  // 可点击的纯图标元素（🔍 查询是 <i class="plate-field__search">，不是 button）：
  // cursor:pointer 才当可点，过滤掉下拉箭头这类装饰图标；宿主是 button/a 的
  // 已随宿主收过，这里只收「裸图标」。
  for (const el of all('i[class*="icon"],span[class*="icon"]')) {
    if (!shown(el)) continue;
    const clsStr = String(el.className || '');
    let cur = '';
    try { cur = getComputedStyle(el).cursor; } catch (e) {}
    // 真机 🔍（plate-field__search）cursor 是 auto 不是 pointer（2026-10-27 快照实测），
    // 不能只认 pointer；search 语义足够特异，class 含 search 的直接放行。
    if (cur !== 'pointer' && !/search/i.test(clsStr)) continue;
    if (el.closest && el.closest('button,a,[role=button]')) continue;
    const ic = iconName(el);
    if (!ic) continue;
    let nm = ic[0];
    let src = ic[1];
    if (/search/i.test(clsStr)) {
      // 搜索类图标无条件命名「搜索」：用例只认 🔍=搜索，sibling 文本是
      // 邻居字段名（自测假页面实测从 label 抓到了隔壁控件的标题，2026-10-27）。
      nm = '搜索';
      src = 'class-btn';
    }
    out.push({tag: el.tagName.toLowerCase(), role: 'button',
      name: nm.slice(0, 80), kind: 'icon-btn', name_src: src,
      cls: classOf(el).slice(0, 60), title: norm(el.getAttribute('title')).slice(0, 60),
      aria_label: norm(el.getAttribute('aria-label')).slice(0, 60)});
  }
  // uView / element 自定义下拉：可点容器是 div（u-select / el-select / ant-select），
  // 内层 input 常是 visibility:hidden —— 只收可见 input 会漏掉整个控件
  // （自定义下拉就是这种，2026-10-27 实测侦察收不到、_select_value 也点不开）。
  const CONT_SEL = '__CONT_SEL__';
  const nearLabel = (el) => {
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
  for (const el of all(CONT_SEL)) {
    if (!shown(el)) continue;
    if (el.querySelector('select')) continue;   // 原生 select 已走上面的常规采集
    const inner = el.querySelector('input,textarea,[placeholder]');
    if (!inner) continue;                        // 没有输入位/占位文本的不当下拉容器
    const lab = nearLabel(el);
    // 占位文本优先取容器里渲染出来的那层（u-select__placeholder），uView 的
    // 内层 input 常常没有 placeholder 属性，占位字是画在 div 里的。
    const phEl = el.querySelector('.u-select__placeholder,.el-select__placeholder,'
        + '.ant-select-selection-placeholder,[class*="placeholder"]');
    const ph = norm(phEl
      ? (phEl.getAttribute && phEl.getAttribute('placeholder')) || txt(phEl)
      : (inner.getAttribute && inner.getAttribute('placeholder')));
    const cn = String(el.className || '');
    out.push({
      tag: el.tagName.toLowerCase(),
      role: 'select-container',
      name: (lab || ph || classOf(el)).slice(0, 80),
      label: lab.slice(0, 40),
      placeholder: ph.slice(0, 60),
      cls: classOf(el).slice(0, 60),
      panel: /u-select/.test(cn) ? 'u-select'
        : /el-select/.test(cn) ? 'el-select'
        : /ant-select/.test(cn) ? 'ant-select' : '',
    });
  }
  return out;
}
"""
