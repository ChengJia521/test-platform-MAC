"""领域术语表（GLOSSARY）。

用途：让生成内容使用团队的真实术语，而不是模型自造词。
与 few-shot 历史用例互补——历史用例教「句式」，术语表教「用词」。
放进 system 层，恒定不变，可被 GLM 缓存命中。
"""

from __future__ import annotations

import os

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
GLOSSARY_PATH = os.path.join(ROOT, "GLOSSARY.md")

# 术语表缺失时的内置兜底：只放**通用测试术语**（控件类型/校验口径/常用交互），
# 一个业务词都不放。项目专属术语由模型按本次需求文档生成，也可能来自项目根的
# GLOSSARY.md；**禁止在这里内置任何业务项目的术语**，否则换个项目就串味。
DEFAULT_GLOSSARY = """- 输入框：可键入文本的控件，需明确必填/选填、最大长度、允许的字符集
- 下拉框：从预设选项中单选或多选的控件，需明确默认项与「全部」语义
- 按钮：触发动作的控件，需区分主按钮/次按钮/图标按钮，说明点击后的可见反馈
- 必填校验：留空提交时应给出明确提示且不发起请求
- 格式校验：手机号/邮箱/日期/编号等按约定格式校验，非法格式要提示具体原因
- 长度校验：按最小/最大长度与边界值设计用例（等于上限、上限+1、空值）
- 枚举校验：取值只能来自约定枚举，越界值应被拦截
- 空态：无数据时展示明确文案，不出现空白页或残留 loading
- 加载态：请求进行中给出 loading/骨架屏，结束后必须消失
- 分页：页码/每页条数/总数一致，翻页后筛选条件不丢失
- 防重复提交：连续点击只发起一次请求，避免重复数据
- 边界值：数值取最小、最大、最小-1、最大+1 四个点验证
- 权限控制：无权限的入口不可见或不可操作，越权请求应被拒绝
- 错误提示：提示文案要说清「哪里错、怎么改」，不能只写「操作失败」"""


def load_glossary() -> str:
    """优先读项目根的 GLOSSARY.md（项目专属术语），缺失则用通用兜底。"""
    if os.path.exists(GLOSSARY_PATH):
        try:
            text = open(GLOSSARY_PATH, encoding="utf-8").read().strip()
            if text:
                return text
        except Exception:  # noqa: BLE001
            pass
    return DEFAULT_GLOSSARY
