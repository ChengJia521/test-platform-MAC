"""步骤取值自测：fill/select 拿到的必须是「最短的干净 token」。

跑法：`.venv\\Scripts\\python.exe scripts\\selftest_step_values.py`

覆盖 2026-10-26 的三个真实错误（都由生成的 script.py 反查出来）：
    1  值越界    「…输入陕YH0009，并选择…」→ fill("陕YH0009，并")
    2  值带字段名「选择车牌颜色蓝色」       → select_option("车牌颜色蓝色")
    3  空值变文本「车牌号输入框为空」       → fill("框为空")
样例文本取自 data/projects/商用大数据 的真实用例，不是编的。
"""

from __future__ import annotations

import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core.ui.step_patterns import _translate_single  # noqa: E402

FAILS: list[str] = []
CHECKED = 0


def _lines(step: str) -> list[str]:
    out: list[str] = []
    _translate_single(re.sub(r"^\s*\d+[、.)]\s*", "", step), out,
                      allow_bare_input=True)
    return [ln.strip() for ln in out]


def _norm(text: str) -> str:
    """把新式定位辅助调用归一到旧式写法，断言只需关心「取到的值对不对」。

    2026-10-27 起字段动作产出 `_fill(page, "字段", "值")` /
    `_select_value(page, "字段", "值")`（定位在脚本里的 _field() 统一解析），
    取值规则本身没变——这里折算回 fill("值") / select_option("值")，
    这样本文件里的历史断言仍然有效，不必逐条重写。
    """
    text = re.sub(r'_fill\(page,\s*"[^"]*",\s*("[^"]*")\)', r'fill(\1)', text)
    text = re.sub(r'_select_value\(page,\s*"[^"]*",\s*("[^"]*")\)',
                  r'select_option(\1)', text)
    return text


def check(desc: str, step: str, want: str, forbid: tuple[str, ...] = ()):
    """want 必须出现在翻译结果里，forbid 任一出现就算失败。"""
    global CHECKED
    CHECKED += 1
    joined = _norm("\n".join(_lines(step)))
    want = _norm(want)
    ok = want in joined and not any(f in joined for f in forbid)
    print(f"[{'OK ' if ok else 'FAIL'}] {desc}")
    if not ok:
        print(f"       步骤：{step}")
        print(f"       期望包含：{want}")
        if forbid:
            print(f"       禁止出现：{forbid}")
        print(f"       实际：{joined!r}")
        FAILS.append(desc)
    return ok


def main() -> int:
    # 需求 1/2：输入值只到下一个动词/标点，不带「车牌号」三字
    check("复合步骤里的车牌只填车牌本身",
          "在「实时位置」table的「车牌号」输入框输入陕YH0009，并选择「车牌颜色」为蓝色",
          '_fill(page, "车牌号", "陕YH0009")',
          ("陕YH0009，并", "车牌号陕YH0009"))
    check("链式「输入X并点击查询」值不被并字污染",
          "切换至「历史轨迹」table，输入陕YH0009并点击【查询】",
          'fill("陕YH0009")', ("陕YH0009并", "陕YH0009，"))
    check("输入车牌号XX：字段名切开当定位",
          "输入车牌号陕YH0009，选择车牌颜色蓝色",
          '_fill(page, "车牌号", "陕YH0009")',
          ("车牌号陕YH0009",))
    check("输入车牌号XX（纯数字车牌）",
          "输入车牌号京A12345", 'fill("京A12345")',
          ("车牌号京A12345",))

    # 需求 3：选择只选颜色本身
    check("无引号写法只选颜色",
          "选择车牌颜色蓝色",
          "_select_value(page, \"车牌颜色\", \"蓝色\")",
          ("车牌颜色蓝色",))
    check("带引号写法只选颜色",
          "选择「车牌颜色」蓝色",
          '_select_value(page, "车牌颜色", "蓝色")', ("车牌颜色蓝色",))
    check("选择…为…只选颜色",
          "手动选择「车牌颜色」为蓝色", '"蓝色")')
    check("黄绿色不被截断",
          "输入车牌号陕YH0009，车牌颜色填黄绿色",
          'fill("陕YH0009")')          # 「填」留 TODO，但不能污染车牌值

    # 需求 4：为空/清空 → ''
    check("输入框为空填空串",
          "保持「车牌号」输入框为空",
          "_field(page, \"车牌号\").fill('')", ("框为空",))
    check("裸字段名 + 为空",
          "车牌号输入框为空",
          ".fill('')", ("框为空",))
    check("清空字段",
          "清空「车牌号」输入框",
          ".fill('')", ("fill(\"框\")",))

    # 回归：本来是好的，不能被改坏
    check("带输入框后缀的字段定位不打 TODO",
          "在「车牌号」输入框输入京A12345",
          '_fill(page, "车牌号", "京A12345")', ("TODO",))
    check("时间区间值整段保留（冒号不是分隔符）",
          "在「查询时段」输入框输入2026-05-25 08:00～2026-05-29 08:00（96小时）",
          'fill("2026-05-25 08:00～2026-05-29 08:00")', ("96小时",))
    check("修改为也能取到值",
          "将「停车时长阈值（分钟）」修改为100",
          '_fill(page, "停车时长阈值（分钟）", "100")')
    check("查询时段输入5",
          "3、将「停车时长阈值（分钟）」输入5", 'fill("5")')
    check("元素词不当值（文件选择窗口）",
          "查看页面并核对本地文件选择窗口", "TODO", (', "窗口")',))
    check("非法数值照填（边界用例要能跑）",
          "在「停车时长阈值（分钟）」输入框中输入abc", 'fill("abc")')

    print()
    print(f"{CHECKED - len(FAILS)}/{CHECKED} 通过"
          + ("" if not FAILS else "：" + "、".join(FAILS)))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
