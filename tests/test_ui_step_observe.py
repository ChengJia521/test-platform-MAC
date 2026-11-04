"""观察类步骤（「查看某某」）的识别与产出。

背景：UI 自动化里「查看「车牌颜色」填充值」「查看未通过列表第6行」这类步骤没有
动作可执行，人工测试也只是看一眼，判定责任在同一步的预期断言上。以前它们全部
落兜底 TODO，报告里待办虚高、真缺口被稀释（2026-11-03 全量 91 条步骤 TODO 里
有 72 条是这种）。

这个文件锁两件事：
1. **不许吞动作**：含动作词的句子绝不判成观察类（吞掉就等于那步没执行）；
2. **注入的 helper 必须能编译**：它是字符串拼进生成脚本的，转义写错会产坏脚本。
"""

from __future__ import annotations

import ast
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core.ui import step_observe as obs  # noqa: E402
from core.ui.step_observe import OBSERVE_HELPERS, is_observe, line  # noqa: E402


# ------------------------------------------------------------------ 识别：是观察
@pytest.mark.parametrize("step", [
    "查看「车牌颜色」填充值",
    "查看未通过列表第6行的校验失败原因",
    "查询完成后查看查询结果反馈列表",
    "查看页面上方查询类型table标签区",
    "确认结果详情页「定位时间」取值",
    "核对导出的行数与页面总数",
    "查看下载记录列表中是否有超过三个月前生成的已完成文件",
])
def test_observe_sentences_are_detected(step):
    assert is_observe(step) is True


# ------------------------------------------------------------------ 识别：不是观察
@pytest.mark.parametrize("step", [
    "点击【开始校验】",
    "在「批量查询-实时位置」文件上传页面上传该模板",
    "查看【开始查询】按钮状态并尝试点击",       # 有真动作，不能吞
    "查看并下载报表",                         # 「下载」在这里是动作不是名词
    "选择一份合法10行模板文件上传",
    "填写3行车牌号、车牌颜色",
    "确认结果详情页「定位时间」取值后返回查询条件",  # 末段「返回」是动作
    "下载步骤未写明按钮名，需人工补 expect_download",
    "呈现场景（播放）没有可定位元素：快照查无此词",
])
def test_action_sentences_are_not_claimed(step):
    assert is_observe(step) is False


def test_empty_and_multiline_are_rejected():
    assert is_observe("") is False
    assert is_observe(None) is False
    assert is_observe("查看列表\n查看详情") is False


def test_time_phrase_is_not_an_action():
    """「上传后查看提示」里的「上传」是时机，不是本步动作。"""
    assert is_observe("上传后查看提示文案") is True
    assert is_observe("查询完成后查看结果列表") is True
    # 但「点击上传后查看」有真动作（先点击），不能归观察类
    assert is_observe("点击上传后查看提示文案") is False


def test_multi_clause_tail_decides():
    """多分句只看末段：前半是数据前提，后半才是观察。"""
    assert is_observe("查询返回方向度数值0的车辆，查看「方向」显示") is True
    # 末段是动作 → 整句不归观察类（前半的「查看」不能把动作吞掉）
    assert is_observe("查看列表，然后点击【导出】") is False


@pytest.mark.parametrize("step", [
    "查看订单列表中每笔订单的支付状态",      # 电商域
    "核对交易流水的实际到账金额",            # 支付域
    "确认账单明细的结算周期与手续费",        # 又一个域
])
def test_recognition_ignores_business_meaning(step):
    """识别只看形态不看业务：换任意领域的名词照样命中。

    两个通用性活靶子（电商订单 / 支付交易）的用例里没有纯观察步骤，这条补上
    「换个域还认不认」的证明——不依赖浏览器，也不往代码里塞业务词。
    """
    assert is_observe(step) is True
    body = _translate(step)
    assert "_observe(page," in body and "TODO" not in body


# ------------------------------------------------------------------ 产出语句
def test_line_is_valid_python_and_keeps_label():
    code = line("查看「车牌颜色」填充值")
    ast.parse(code.strip())                    # 语法必须合法
    assert "_observe(page," in code
    assert "车牌颜色" in code
    assert "TODO" not in code                   # 观察类不再产 TODO


def test_line_escapes_quotes_in_label():
    """步骤里的双引号不能破坏生成的字符串字面量。"""
    code = line('查看"异常"标记')
    ast.parse(code.strip())


def test_helpers_block_compiles():
    """helper 是拼进生成脚本的源码块：转义写错会产出坏脚本（ast 直接拦）。"""
    ast.parse(OBSERVE_HELPERS)
    assert "def _observe(" in OBSERVE_HELPERS
    assert "observed.txt" in OBSERVE_HELPERS


def test_helpers_use_the_defined_screenshot_dir():
    """脚本 header 定义的是 `_SCREENSHOT_DIR`。

    helper 里写成 `SCREENSHOT_DIR` 会 NameError，而调用处包了 try/except →
    **静默失败**：截图与留证一条都没落过盘，界面上还看不出问题（2026-11-03 发现
    canvas 截图从未成功，run 目录里 screenshots/ 根本不存在）。
    """
    import re

    from core.ui.canvas_helpers import CANVAS_HELPERS
    for block in (OBSERVE_HELPERS, CANVAS_HELPERS):
        assert not re.search(r"(?<![_\w])SCREENSHOT_DIR", block), \
            "helper 用了未定义的 SCREENSHOT_DIR（应为 _SCREENSHOT_DIR）"


def test_helpers_are_injected_into_generated_script():
    """注入点漏了 = 生成物跑起来 NameError: _observe（比生成期报错更难查）。"""
    from core.ui.locator_blocks import LOCATOR_HELPERS
    assert "def _observe(" in LOCATOR_HELPERS


# ------------------------------------------------------------------ 端到端
def _translate(step: str) -> str:
    from core.ui.step_patterns import _translate_single
    out: list[str] = []
    _translate_single(step, out, False)
    return "\n".join(out)


def test_observe_step_produces_no_todo():
    body = _translate("查看未通过列表第6行的校验失败原因")
    assert "_observe(page," in body
    assert "TODO" not in body


def test_action_step_is_not_swallowed_by_observe():
    body = _translate("点击【开始校验】")
    assert "_observe(page," not in body
    assert "开始校验" in body


def test_canvas_step_is_not_claimed_by_observe():
    """呈现层句子（canvas 分支）不能被观察类接管：那边的 TODO 要人工比对截图，
    混进「看一眼」类会被当成不需要人管的项。"""
    body = _translate("呈现场景（播放）没有可定位元素：快照查无此词，属 canvas")
    assert "_observe(page," not in body
