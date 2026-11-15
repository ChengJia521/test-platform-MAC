"""生成脚本的「注入块构建」：SELECTORS 常量 + 降级链/登录态常量与运行时块。（从 script_generator 拆出）"""

from __future__ import annotations

from core.ui.locator_heal import RESOLVER_HEAL, load_page_sigs, load_reg_structs
from core.ui.locator_resolver import RESOLVER_CORE, load_kb_patches
from core.ui.storage_state import STORAGE_HELPERS, state_path as _storage_path


def _selector_block(used: dict) -> str:
    """把本次**真正用到**的映射条目注入脚本（`SELECTORS` 常量）。

    只注入用到的条目：全表几百条会让脚本臃肿，而运行时 `_click_named` / `_field`
    只可能查被翻译器引用过的名字。`repr()` 输出即为合法 Python 字面量
    （JSON 的 true/false 是小写，直接 dumps 进去会 SyntaxError，所以条目里
    刻意只存 str/int，见 selectors._ENTRY_KEYS）。
    """
    if not used:
        return ""
    return "# 环境侦察得到的定位映射表：key = 步骤里写的名字，value = 真实 role/属性\n" \
           f"SELECTORS = {used!r}\n\n"


def _resolve_block(project: str) -> str:
    """降级链的生成期注入：KB 补丁 / 页面签名 / 结构路径常量 + 运行时块。

    全部缺省为空 dict：没有 heal_kb / 快照 / 注册表时，链自动退化成
    「L1 语义链 → L2 contains」，行为与改造前一致，不会凭空报错。
    末尾附登录态复用块：UI_STORAGE_STATE 未设环境变量时按项目给默认落盘路径。
    """
    from core.ui import field_alias as _fa
    out = ["# 定位降级链生成期常量（来源：heal_kb / 快照签名 / 选择器注册表）",
           # 文档字段名 → 页面字段名（项目 config/vocab_alias.json 的 field_alias）。
           # 空表 = 零变化；字段叫什么名字是项目事实，代码里不写任何具体名字。
           "FIELD_ALIAS = %r" % (_fa.current() if project else {}),
           "KB_PATCHES = %r" % (load_kb_patches(project) if project else {}),
           "PAGE_SIGS = %r" % (load_page_sigs(project) if project else {}),
           "REG_STRUCTS = %r" % (load_reg_structs(project) if project else {}),
           "", RESOLVER_CORE, RESOLVER_HEAL, STORAGE_HELPERS]
    if project:
        out.append("UI_STORAGE_STATE = UI_STORAGE_STATE or %r"
                   % _storage_path(project))
    return "\n".join(out) + "\n"
