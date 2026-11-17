"""动态复制文案 / 测试数据守卫分支（从 assertion_rules 拆出，控制主文件行数）。

两条纯句式 / 形态规则，**零项目词**，解决「这一类」问题而非单个项目实例：

① 动态复制文案：确认框、Toast、错误提示的复制文案（「文案为「X」」「提示「X」」…）
   本身就是断言目标 → 断「页面含该文案」。动态文案本就不在静态快照里，不受证据闸
   限制（证据闸只挡「文档话术误当页面文案」，不挡「界面动态生成的复制文案」）。

② 测试数据守卫：引号里是测试人员录入的合成值（测试X / 车牌 / 手机号 / 编号…）
   → 断「页面显示该录入值」，不等同「页面查无此词」落 TODO。

两条都只认语言形态与通用合成值形态，不认任何业务字段名、页面名、项目词。
"""
from __future__ import annotations

import re
from core.ui.assertion_tokens import _lit

from core.ui import test_data_guard

# 动态复制文案：引号前的关键词（长词在前，避免被短词抢匹配）。
# 刻意**不含裸「提示/告警」**：那类句子有既定契约（test_ui_prompt_assert 锁定）——
# 有证据断文案、无证据降级断错误区域，必须走证据门；这里只收「文案为/确认文案/
# 弹窗提示/提示文案/告警文案」这类**明确点名复制文案**的形态。
_COPY_KW = r"(?:确认文案|弹窗提示|提示文案|告警文案|文案)"
_COPY_RE = re.compile(_COPY_KW + r"\s*[为：:「『]?\s*[「『]([^」』]{2,160})[」』]")


def dynamic_branch(src: str) -> tuple[str, str, str] | None:
    """动态复制文案 + 测试数据守卫。命中返回 (code, kind, note)，否则 None。"""
    # ① 动态复制文案：界面动态生成的确认/提示复制文案，整句目的就是验证它出现。
    _m = _COPY_RE.search(src)
    if _m:
        _copy = _m.group(1).strip()
        if _copy and "【待确认】" not in _copy and "待确认" not in _copy:
            return (f'expect(page.locator("body")).to_contain_text("{_lit(_copy)}")',
                    "text", f"动态弹窗/确认文案「{_copy[:24]}」→ 断言页面显示该文案")

    # ② 测试数据守卫：引号里是录入的合成测试值，断言页面显示该值即可。
    #    但**否定语境下不能断出现**：「不显示名称「测试目录A2」的菜单项」断成
    #    「页面含测试目录A2」正好相反（必假失败）。否定语境留给后续否定分支/TODO。
    if not re.search(r"不显示|不展示|隐藏|不存在|未出现|不可见|不再出现", src):
        for _mt in re.finditer(r"[「『]([^」』]{1,40})[」』]", src):
            _v = _mt.group(1).strip()
            if _v and test_data_guard.match(_v):
                return (f'expect(page.locator("body")).to_contain_text("{_lit(_v)}")',
                        "text", f"「{_v[:20]}」为录入的测试值 → 断言页面显示该值（测试数据守卫）")
    return None
