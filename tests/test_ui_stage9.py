"""阶段8 收尾批（2026-10-29 第二日）：技术债拆分 + 最后一批平台可修。

对应 run 20261029-192751 的 5 条失败：
- #79/#78「勾选显隐开关」翻译按 `get_by_role("checkbox")` 猜 → 15s 空等。
  真机（probe_stage9）：结果列表页每车一个 `role=switch`，checkbox 只有
  「全选 + 卡片勾选」。
- #40/#63「查看未通过列表第 N 行」预期写「行号3」（连句），页面是**表格两列**
  （行号 / 校验失败原因）→ `to_contain_text("行号3")` 100% 假失败。
- #48 校验全通过态没有【重新上传】（只有【返回】/【开始查询】）→ 断言挂假。

另外锁住本轮的技术债拆分：step_patterns 一家 + locator_actions 都在 ≤400 行内
（2026-11-13 由 300 放宽到 400，与全局体量闸 tests/test_file_size_budget.py 的
LIMIT=400 统一；300 逼出过「为压行而压行」的反模式——拆分要有目的，不为凑行数改）。
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

from core.ui import action_lexicon as alx                            # noqa: E402
from core.ui import action_map as amp                                # noqa: E402
from core.ui import action_map_visual as amv                         # noqa: E402
from core.ui import action_patterns as ap                            # noqa: E402
from core.ui import assertion_map as am                              # noqa: E402
from core.ui import locator_actions as la                            # noqa: E402
from core.ui import locator_assert as las                            # noqa: E402
from core.ui import locator_blocks as lb                             # noqa: E402
from core.ui import nav_prelude as navp                              # noqa: E402
from core.ui import selector_match as smatch                         # noqa: E402
from core.ui import selector_tracker as strk                         # noqa: E402
from core.ui import selectors as selmap                              # noqa: E402
from core.ui import step_click as sc                                 # noqa: E402
from core.ui import step_ctx as sctx                                 # noqa: E402
from core.ui import step_lexicon as slx                              # noqa: E402
from core.ui import step_patterns as sp                              # noqa: E402
from core.ui import step_precondition as spc                         # noqa: E402
from core.ui import step_targets as stg                              # noqa: E402


def _lines(mod) -> int:
    with open(mod.__file__, encoding="utf-8") as fh:
        return sum(1 for _ in fh)


# ------------------------------------------------- ① 显隐开关是 switch 不是 checkbox

def test_visibility_toggle_uses_switch_role(real_projects):
    """「勾选N辆车的显隐开关」→ 逐个点 `div.u-switch`，不碰 checkbox。

    probe_stage9 真机：结果列表页 6 辆车时 `div.u-switch`=6 且全可见，
    `role=switch` 命中的 `input.u-switch__input` 6/6 **不可见**（uView 把它藏了），
    checkbox=7（全选 + 卡片勾选）。按 checkbox 或按 input 都会 15s 空等
    （run 192751 / 20261029-200527 test_79）。

    必须带 `:visible`：`_ready()` 用 `loc.wait_for()`，多元素定位器会被折成
    `.first`——页面上只要留一个隐藏的 div.u-switch，整条就 15s 空转
    （run 20261029-201017 test_05 实证）。
    """
    lines, _rest = ap.translate("勾选5辆车的显隐开关")
    body = "\n".join(lines)
    assert 'locator("div.u-switch:visible")' in body
    assert 'get_by_role("switch")' not in body
    assert "checkbox" not in body
    assert "range(5)" in body


def test_visibility_toggle_ordinal_points_one_switch():
    """「再勾选显隐开关选中第2辆车」只点第 2 个开关（序号不是数量）。

    `_count` 会把「第2辆」读成「一共 2 台」→ 连点前两个，把第 1 辆又关掉。
    """
    lines, _rest = ap.translate("再勾选显隐开关选中第2辆车")
    body = "\n".join(lines)
    assert 'locator("div.u-switch:visible").nth(1)' in body
    assert "range(" not in body


def test_select_result_card_uses_item_checkbox():
    """「在历史轨迹结果列表页选中1辆车的卡片」→ 点结果卡片的勾选框。

    原来落到「TODO 手工补充」（run 20261029-201017 test_04 步骤07），导致
    「第2辆车」的开关点了也只有 1 条轨迹。checkbox 一共 7 个（全选 + 6 卡片），
    所以不能按 `get_by_role("checkbox").first`（那是全选），要按卡片容器取。
    """
    lines, _ = ap.translate("在历史轨迹结果列表页选中1辆车的卡片")
    body = "\n".join(lines)
    assert 'div.result-item label.u-checkbox' in body
    assert "nth(0)" in body
    assert 'get_by_role("checkbox")' not in body


def test_plain_checkbox_still_uses_checkbox():
    """不带「显隐/开关」的勾选仍走复选框（别把普通勾选改坏）。"""
    lines, _ = ap.translate("勾选2辆车的复选框")
    body = "\n".join(lines)
    assert 'get_by_role("checkbox")' in body and "switch" not in body


# --------------------------------------------- ② 未通过列表：两列断言（行号 + 原因）

def test_not_passed_row_uses_two_column_assertion(real_projects):
    """「该行显示行号3、…、校验失败原因「车牌号为空」」→ `_expect_row`，不是连句断言。"""
    code, kind, _note = am.one(
        "3、该行显示行号3、车牌号为空、车牌颜色蓝色、校验失败原因「车牌号为空」；【开始查询】仍可点击",
        "商用大数据", "查看未通过列表第3行内容")
    assert code == '_expect_row(page, "车牌号为空")', code
    assert kind == "det"
    assert "行号3" not in code


def test_expect_row_helper_asserts_header_and_cell(real_projects):
    """helper 断的是「表头有行号列 + 该原因的行 + 行号单元格」，不是正文连句。

    真机表头：行号 / 车牌号 / 车牌颜色 / (时间列) / 校验失败原因（probe_stage9_bad）。
    文档写「开始时间为空」而页面写「开始时间不能为空」→ helper 要两种都试。

    行定位必须 `tr, [role="row"]` 两种口径：run 20261029-201017 实测「含校验失败原因
    的 table」里只有表头一行，数据行是 `role=row` 的兄弟节点 → 只在 table 里找
    永远只剩表头（「实际行：行号 车牌号 车牌颜色 校验失败原因」）。
    """
    # 先还原内置默认再断言：前面的用例可能带着项目词表跑过 generate，
    # 全局 ASSERT_HELPERS 会停在叠加态（use("") = 还原默认）。
    las.use("")
    h = las.ASSERT_HELPERS
    # 2026-10-29 阶段11：签名加 also（阈值值锚点）；候选文案走 _row_cands（文档措辞→
    # 产品文案别名表，probe_stage10b 取证）。
    assert "def _expect_row(page, reason, row_no: int = 0, also" in h
    assert "校验失败原因" in h and "行号" in h
    assert "_row_cands(reason)" in h
    assert 'endswith("为空")' in h and "不能为空" in h
    assert "_ROW_ALIAS" in h
    # 通用性红线：业务别名不进内置默认（默认空表），项目词表见
    # data/projects/<项目>/config/vocab_alias.json（叠加行为由 test_platform_generic 覆盖）。
    assert "_ROW_ALIAS = {}" in h
    assert "_re.compile" in h                      # 行号列必须是数字（不锁死值）
    assert "u-dialog__body" in h                   # 范围是「数据校验」弹窗，不是单张 table
    assert '[role="row"]' in h and '[role="cell"]' in h


def test_track_count_assertion_has_no_page_text(real_projects):
    """「地图同时显示2条轨迹」不能断页面正文——页面上没有这句文案。

    真机 run 20261029-201017 test_04/05 实测正文只有「历史轨迹结果列表 全选 · 共 6 辆」，
    `to_contain_text("2条轨迹")` 100% 假失败 → 降级为结构弱断言。
    2026-11-02 真机 run 20261102-113317 test_60/61 教训：result-item 在部分页面
    DOM 存在但整体 hidden（33 次解析到 hidden），单断它就是假失败 → 改成
    「任一可见结构」（卡片/画布/容器 or-visible）单行断言。
    """
    code, kind, _note = am.one("8、地图同时显示2条轨迹，未超出至多5条的上图限制",
                               "商用大数据", "再勾选显隐开关选中第2辆车")
    assert kind == "weak", (code, kind)
    assert "条轨迹" not in code
    assert "canvas:visible" in code and "result-item:visible" in code
    assert code.strip().startswith("expect(")      # 单行，拼装时逐行缩进


def test_expect_row_wired_into_locator_helpers():
    """helper 必须真的拼进生成脚本的 helper 段，否则生成代码 NameError。"""
    assert "def _expect_row(" in lb.LOCATOR_HELPERS
    assert "def _expect_value(" in lb.LOCATOR_HELPERS


# ------------------------------------------- ③ 校验通过态没有【重新上传】

def test_reupload_click_keeps_alias_path():
    """「重新上传」仍走 `_click_named`（别名 重新上传→返回 已在 element_names 里）。

    通过态只有【返回】，别名机制负责降级；不要再叠一层 _click_either。
    """
    code = sc.click_line("重新上传", step="在字段校验页面点击【重新上传】")
    assert "_click_named(page, \"重新上传\")" in code
    assert "_click_either" not in lb.LOCATOR_HELPERS
    assert not hasattr(la, "_click_either")


# ------------------------------------------------------ ④ 技术债：文件行数红线

def test_batch_prelude_builds_golden_path(real_projects):
    """用例从「结果列表页」这种中间状态开始、自己没写导航 → 补主流程 golden path。

    真机 run 20261029-201017 test_05（#79）：步骤只有「勾选5辆车的显隐开关」，
    前置条件写「历史轨迹结果列表页查询成功车辆不少于6辆」——脚本从首页点开关，
    页面上一个可见 `div.u-switch` 都没有，15s 空转。
    """
    case = {"用例标题": "【边界】批量历史轨迹最多5条轨迹同时上图",
            "前置条件": "1. 历史轨迹结果列表页查询成功车辆不少于6辆",
            "测试步骤": "1、勾选5辆车的显隐开关\n2、查看地图轨迹条数"}
    body = "\n".join(navp.batch_lines(case, "商用大数据"))
    assert "批量历史轨迹查询模板-正向.xlsx" in body
    for word in ("_upload(page", "开始校验", "开始查询", "查看结果"):
        assert word in body, word
    assert "_data_dir()" in body            # 生成器要据此补发 _data_dir helper


def test_batch_prelude_not_added_when_case_navigates(real_projects):
    """用例自己写了上传/查询（#78 这种全流程用例）→ 不补前置，别重复跑一遍。"""
    case = {"用例标题": "【正向】结果反馈页点击【查看结果】逐条选中成功车辆轨迹上图",
            "前置条件": "1. 批量历史轨迹查询结果中含查询成功车辆5辆",
            "测试步骤": "1、在模板中填写3行车牌号\n2、上传并选择该文件\n3、点击【开始校验】"}
    assert navp.batch_lines(case, "商用大数据") == []


def test_nav_lines_prefers_batch_branch(real_projects):
    """`lines()` 是生成器唯一入口，批量前置要能从它出来。"""
    case = {"用例标题": "【边界】批量历史轨迹最多5条轨迹同时上图",
            "前置条件": "1. 历史轨迹结果列表页查询成功车辆不少于6辆",
            "测试步骤": "1、勾选5辆车的显隐开关"}
    got = navp.lines(case, "勾选5辆车的显隐开关", "商用大数据")
    assert got and "_upload(page" in "\n".join(got)


# --------------------------------------- ⑤ 边界「尝试操作」要容错 + 数据文件挑选

def test_try_click_wraps_attempt_steps():
    """「尝试勾选第6辆车」预期就是点不到 → `_try_click`，不能 `_ready(...).click()`。

    run 20261029-202019 test_05 步骤03：产品上限「至多5条轨迹同时上图」，
    第 6 个开关不可点，`_ready` 干等 15s 把边界用例变成失败。
    """
    body = "\n".join(ap.translate("尝试勾选第6辆车的显隐开关")[0])
    assert "_try_click(" in body and "_ready(" not in body
    # 不带「尝试」的同一句仍要严格等待：点了没反应在正常步骤里就是缺陷
    normal = "\n".join(ap.translate("勾选第6辆车的显隐开关")[0])
    assert "_ready(" in normal and "_try_click" not in normal


def test_try_click_helper_wired_and_tolerant():
    assert "def _try_click(" in lb.LOCATOR_HELPERS
    h = lb.LOCATOR_HELPERS
    seg = h[h.index("def _try_click("):]
    seg = seg[:seg.index("return False") + 12]
    assert "except Exception" in seg and "wait_for" in seg


def test_pick_prefers_file_named_like_the_case():
    """同场景多模板时按用例正文挑：17 行混合错误的文件不能顶替「开始时间为空」。

    真机 run 20261029-202019 test_03：拿到「各数据异常.xlsx」→ 校验页没有
    「开始时间为空」那一行，断言必然失败。
    """
    from core.ui import data_files as df
    files = ["批量历史轨迹查询模板-各数据异常.xlsx",
             "批量历史轨迹查询模板-开始时间为空-异常.xlsx"]
    got = df.pick(files, "【异常】模板开始时间为空展示行号与失败原因开始时间为空",
                  module="车辆查询-批量历史轨迹查询", step="'历史轨迹'")
    assert got == "批量历史轨迹查询模板-开始时间为空-异常.xlsx", got


def test_pick_rejects_file_pointing_to_other_field():
    """字段不同不能顶替：「结束时间为空」用例不许拿「开始时间为空」的模板。

    真机 run 20261029-203759：新建「开始时间为空-异常.xlsx」后，它与「各数据异常」
    同属 invalid，8 条模板异常用例全被抢走 → 6 条 skip、2 条 failed（基线全绿）。
    """
    from core.ui import data_files as df
    files = ["批量历史轨迹查询模板-各数据异常.xlsx",
             "批量历史轨迹查询模板-开始时间为空-异常.xlsx"]
    got = df.pick(files, "【异常】模板结束时间为空展示失败原因结束时间为空",
                  module="车辆查询-批量历史轨迹查询", step="'历史轨迹'")
    assert got == "批量历史轨迹查询模板-各数据异常.xlsx", got


def test_pick_rejects_file_pointing_to_other_state():
    """字段相同、状态不同也不能顶替：「开始时间在6个月之前」≠「开始时间为空」。

    两者最长公共子串是「开始时间」4 字（≥4 的阈值），只按相关性会误选。
    """
    from core.ui import data_files as df
    files = ["批量历史轨迹查询模板-各数据异常.xlsx",
             "批量历史轨迹查询模板-开始时间为空-异常.xlsx"]
    got = df.pick(files, "【异常】模板开始时间在6个月之前展示失败原因",
                  module="车辆查询-批量历史轨迹查询", step="'历史轨迹'")
    assert got == "批量历史轨迹查询模板-各数据异常.xlsx", got


def test_pick_keeps_only_candidate_when_everything_conflicts():
    """唯一候选即使字段/状态对不上也照旧返回（不因过滤把用例打成 skip）。"""
    from core.ui import data_files as df
    files = ["批量历史轨迹查询模板-开始时间为空-异常.xlsx"]
    got = df.pick(files, "【异常】模板结束时间为空展示失败原因结束时间为空",
                  module="车辆查询-批量历史轨迹查询", step="'历史轨迹'")
    assert got == "批量历史轨迹查询模板-开始时间为空-异常.xlsx", got


def test_recon_click_namespace_matches_script_header():
    """侦察的 exec 命名空间要和生成脚本头部对齐：helper 里有模块级 `re.compile`。

    漏 `re` 的后果是整轮侦察 0 页面（报「地址可能不可达」），比报错更难查。
    """
    from core.ui.recon_scan import click_ns
    ns = click_ns()
    assert "_click_named" in ns
    assert "_PLATE_TEXT_RE" in ns          # 模块级 re.compile 的那一行执行成功


def test_ui_translation_files_under_400_lines():
    """翻译层每个文件都 ≤400 行（与全局体量闸 LIMIT=400 统一）。

    2026-11-13 由 300 放宽到 400：300 逼出过「为压行而压行」的反模式——
    为了凑行数把注释压扁、把逻辑硬挤进一行，代码反而更难读。拆分要有目的。
    """
    from core.ui import locator_click as lc
    from core.ui import locator_try as lt
    from core.ui import data_files as dfm
    from core.ui import data_scenario as dsc
    from core.ui import param_plan as pp
    from core.ui import script_generator as sg
    for mod in (sp, slx, sc, spc, la, las, lb, amp, alx, amv, navp, lc, lt, pp, sg,
                dfm, dsc, sctx, stg, selmap, smatch, strk):
        assert _lines(mod) <= 400, "%s 超 400 行：%d" % (mod.__name__, _lines(mod))


def test_step_patterns_reexports_lexicon():
    """词法常量搬到 step_lexicon 后，旧引用（tests/selftest 取 _UPLOAD_RE）不能断。"""
    from core.ui.step_patterns import _CHECK_RE, _UPLOAD_RE  # noqa: F401
    assert _UPLOAD_RE.search("上传该模板")
    assert _CHECK_RE.search("查看字段校验")
    assert sp._L == slx._L and sp._R == slx._R
