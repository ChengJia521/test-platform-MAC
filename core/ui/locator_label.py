"""生成脚本「按表单标签找控件」的辅助块（拼进 HEADER，与定位辅助同级）。

为什么单独一块：`_field()` 的猜测链（placeholder → aria-label → title → id →
label）对手写标签的系统很有效，但对**表单框架**（uView / Element）生成的页面
会整条落空——2026-10-27 实测「停车时长阈值（分钟）」：

    <label for="u-id-7307-35">停车时长阈值(分钟)</label>
    <input placeholder="请输入5-10000内的正整数" id="u-id-7307-35">

- 用例写全角括号「（分钟）」，页面写半角「(分钟)」→ get_by_label 匹配不到；
- placeholder 是**校验提示**，压根不含字段名 → placeholder 链也落空；
- id 是每次加载新生成的 → 不能写进映射表。

只有一种找法：按 label 的文案（归一化全角/半角、空格、星号后比对）找到 label，
再顺着 `for` 或同一个表单项取控件。这段逻辑只在 `_field()` 最后兜底时才跑，
不影响原有链路（placeholder 命中率更高，仍排在最前）。
"""

__all__ = ["LABEL_HELPERS"]

LABEL_HELPERS = r'''
# ------------------------------------------------- 按表单标签结构找控件（兜底）
# 表单框架生成的 label 带 for，但文案里是全角/半角、空格、必填星号各不相同，
# 用例里的字段名不可能和它逐字相同；placeholder 又常写校验提示（「请输入
# 5-10000内的正整数」）。所以归一化后按 label → for → 控件找。
_LABEL_JS = r"""
(want) => {
  const norm = (s) => String(s || '')
    .replace(/\uff08/g, '(').replace(/\uff09/g, ')')
    .replace(/\uff1a/g, ':').replace(/[\s\u00a0\uff0a*]/g, '').toLowerCase();
  const w = norm(want);
  if (!w) return '';
  const labs = Array.from(document.querySelectorAll(
    'label, .u-form-item__label, .el-form-item__label, [class*="__label"],'
    + ' .u-select__prefix, .el-select__placeholder'));
  const el = labs.find((x) => norm(x.textContent) === w)
          || labs.find((x) => norm(x.textContent).indexOf(w) >= 0);
  if (!el) return '';
  const attr = el.getAttribute('for');
  if (attr) return '[id="' + attr.replace(/"/g, '') + '"]';
  // 字段容器：优先 form-item；没有就沿 DOM 向上找「同时含 prefix 标签与控件」
  // 的最近祖先。用 el.parentElement 会串位——uView 的 .u-select__prefix 的父级
  // 是整个查询区容器，querySelector('input') 拿到的是**别的字段**的输入框
  // （真机 2026-11-13 冷链：「所属部门」读成「用户状态 请选择」）。
  let item = el.closest('.u-form-item, .el-form-item, .form-item,'
                      + ' [class*="form-item"], .u-select, .el-select');
  if (!item) {
    let n = el.parentElement;
    while (n && n !== document.body) {
      const hasBox = n.querySelector('input, textarea, [role="combobox"]');
      const hasTag = n.querySelector('.u-select__prefix, .el-select__placeholder,'
                                  + ' [class*="__label"], label');
      if (hasBox && hasTag && hasTag !== el) { item = n; break; }
      n = n.parentElement;
    }
  }
  item = item || el.parentElement;
  const box = item ? item.querySelector('input, textarea, [role="combobox"]') : null;
  if (!box) return '';
  if (box.id) return '[id="' + box.id.replace(/"/g, '') + '"]';
  return '';
}
"""


def _label_box(page, label):
    """按标签文案找控件；找不到返回 None（由调用方继续/报错）。"""
    try:
        sel = page.evaluate(_LABEL_JS, str(label))
    except Exception:
        return None                      # 老浏览器/假 page：当作没这条兜底
    if not sel:
        return None
    try:
        loc = page.locator(str(sel))
        return loc.first if loc.count() else None
    except Exception:
        return None
'''
