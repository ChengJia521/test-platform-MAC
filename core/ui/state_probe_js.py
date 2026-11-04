"""探针用的 DOM 采集脚本：可见文本 / 可见输入框 / 可见按钮。

单独成文件的原因：这三段 JS 是本模块里最长、最独立的部分，混在编排代码里
既容易看漏边界，也会让 `state_probe` 撑破 300 行预算。它们只回答**问题**，
不含任何判定逻辑（白名单/去噪都在 Python 侧），换项目照用。
"""

# 抓「可见文本行」：只取有尺寸、非隐藏的文本节点，单行长度设上限过滤整段 DOM。
TEXT_JS = """() => {
  const out = [], seen = new Set();
  const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT, null);
  let n;
  while ((n = walk.nextNode())) {
    const t = (n.nodeValue || '').trim();
    if (!t || t.length > 120 || seen.has(t)) continue;
    const el = n.parentElement;
    if (!el) continue;
    const st = getComputedStyle(el);
    if (st.display === 'none' || st.visibility === 'hidden' || st.opacity === '0') continue;
    const r = el.getBoundingClientRect();
    if (r.width < 2 || r.height < 2) continue;
    seen.add(t); out.push(t);
    if (out.length >= 400) break;
  }
  return out;
}"""


# 抓「当前可见的按钮文本」：提交查询必须用**这一屏**的按钮名。映射表是整页 + 所有
# 页签的并集，同一个位置在不同页签可能叫不同名字（真机：默认页给「搜索」，
# 页签里实际是「查询」）——按表里的名字点，页签里永远点不中。
BUTTONS_JS = """() => Array.from(document.querySelectorAll('button, [role=button]'))
  .filter(el => {
    const st = getComputedStyle(el);
    if (st.display === 'none' || st.visibility === 'hidden' || el.disabled) return false;
    const r = el.getBoundingClientRect();
    return r.width > 4 && r.height > 4;
  })
  .map(el => (el.innerText || el.getAttribute('aria-label') || '')
    .replace(/\\s+/g, '').slice(0, 20))
  .filter(Boolean)"""


# 抓「此刻可见的输入框」：名字取 placeholder/aria-label/title/关联 label/同父首行。
# 为什么不用映射表：表是整页 + 所有页签的并集，页签没切过去的字段在页面上根本
# 不存在，硬填只会空转（2026-11-03 首轮真机：页签甲里的字段在页签乙页面上失败）。
FIELDS_JS = """() => {
  const out = [], seen = new Set();
  document.querySelectorAll('input, textarea').forEach(el => {
    if (el.type === 'hidden' || el.disabled) return;
    const st = getComputedStyle(el);
    if (st.display === 'none' || st.visibility === 'hidden') return;
    const r = el.getBoundingClientRect();
    if (r.width < 16 || r.height < 6) return;
    let name = el.getAttribute('placeholder') || el.getAttribute('aria-label')
      || el.getAttribute('title') || '';
    if (!name && el.id) {
      const l = document.querySelector('label[for="' + el.id + '"]');
      if (l) name = (l.innerText || '').trim();
    }
    if (!name) {
      const wrap = el.closest('label');
      if (wrap) name = (wrap.innerText || '').trim();
    }
    if (!name && el.parentElement) name = (el.parentElement.innerText || '').split('\\n')[0].trim();
    name = (name || '').replace(/\\s+/g, ' ').slice(0, 40).trim();
    if (!name || seen.has(name)) return;
    seen.add(name); out.push(name);
  });
  return out.slice(0, 12);
}"""


# 面板/弹层作用域版：与 FIELDS_JS 同一套取名规则，但只在传入的根节点里找。
# 浮层下页面底层输入框仍 visible，整页取会把不在面板里的字段一起返回（2026-11-03）。
FIELDS_ROOT_JS = """(root) => {
  if (!root) return [];
  const out = [], seen = new Set();
  root.querySelectorAll('input, textarea').forEach(el => {
    if (el.type === 'hidden' || el.disabled) return;
    const st = getComputedStyle(el);
    if (st.display === 'none' || st.visibility === 'hidden') return;
    const r = el.getBoundingClientRect();
    if (r.width < 16 || r.height < 6) return;
    let name = el.getAttribute('placeholder') || el.getAttribute('aria-label')
      || el.getAttribute('title') || '';
    if (!name && el.id) {
      const l = document.querySelector('label[for="' + el.id + '"]');
      if (l) name = (l.innerText || '').trim();
    }
    if (!name) {
      const wrap = el.closest('label');
      if (wrap) name = (wrap.innerText || '').trim();
    }
    if (!name && el.parentElement) name = (el.parentElement.innerText || '').split('\\n')[0].trim();
    name = (name || '').replace(/\\s+/g, ' ').slice(0, 40).trim();
    if (!name || seen.has(name)) return;
    seen.add(name); out.push(name);
  });
  return out.slice(0, 12);
}"""


