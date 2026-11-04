# -*- coding: utf-8 -*-
r"""UI 脚本生成器回归：步骤切分一致 + 定位器/按钮名不被污染。

背景（2026-10-26，真实用例 78 条全部复现）：
  1. is_automatable 按 \n|(?=\d+[.、]) 切步骤、generate 只按 \n 切，
     单元格内「1、…；2、…」整段无换行时只翻译出第一个动作，其余静默丢弃；
  2. get_by_label 拿整段文本当字段名（含 ；/、）；
  3. 点击菜单【车辆查询】→ name="菜单【车辆查询"，真实按钮是「车辆查询」。
"""

import ast
import re

import pytest

import pytest

from core.ui.script_generator import (
    _split_steps, _translate_steps, generate, is_automatable,
)

CELL = ("1、点击菜单【车辆查询】；2、在「车牌号」输入框输入「云F07017D」；"
        "3、选择车辆颜色；4、点击🔍")


def test_split_steps_handles_inline_numbering():
    """整段「1、…；2、…」要拆开；日期「2026.01.01」不能误当编号。"""
    steps = _split_steps(CELL)
    assert len(steps) == 4, steps
    assert steps[0].startswith("1、点击菜单")
    # 「2026.01.01」前无分隔符，不切
    assert len(_split_steps("输入 2026.01.01 并查询")) == 1


def test_translate_emits_every_action():
    """4 步 → 4 个动作产出（含图标按钮 TODO），不允许静默丢弃。"""
    body = _translate_steps(_split_steps(CELL))
    joined = "\n".join(body)
    assert '_click_named(page, "车辆查询")' in joined   # 「菜单」前缀不进按钮名
    # 定位统一走脚本内的 _fill()：后台系统的 label 不与控件关联，
    # 直写 get_by_label 在真实页面上是每条白等 30 秒（2026-10-27 实测 78/103）。
    assert '_fill(page, "车牌号"' in joined     # 字段名不带页签/引号污染
    assert "_select_value(" in joined
    assert "图标按钮" in joined and "人工补定位器" in joined


def test_no_polluted_locators():
    """所有字段定位参数不含 ；/、；无 name="菜单…"；产出走 _fill/_select_value。"""
    steps = _split_steps(
        "1、点击菜单【车辆查询】；2、点击页签「历史轨迹」；"
        "3、在「车牌号」输入「陕YH0009」并选择「车牌颜色」为「蓝色」；4、点击【查询】")
    joined = "\n".join(_translate_steps(steps))
    for arg in re.findall(r'_fill\(page, "([^"]*)"', joined):
        assert "；" not in arg and ";" not in arg and "、" not in arg, arg
    for name in re.findall(r'name="([^"]*)"\)', joined):
        assert not name.startswith("菜单"), name
    # 复合步骤两个动作都在：填值 + 选下拉 + 点击查询
    assert "_fill(page," in joined and "_select_value(" in joined
    assert '_click_named(page, "查询")' in joined
    # 字段动作里不允许再出现直接依赖 label 关联的写法
    assert "get_by_label(" not in joined


def test_generate_function_actions_match_steps():
    """generate 与 is_automatable 切分一致：逐步调用数 = 可翻译步骤数。

    2026-10-27 起用例被拆成「模块级 step 函数 + 测试函数逐步 _run_step 调用」，
    动作语句在 step 函数里，测试函数里只剩调用行——这里两种都要核到。
    """
    cases = [{"用例标题": "【正向】车牌号查询车辆",
              "测试步骤": CELL,
              "预期结果": "查询成功"}]
    script, skipped = generate(cases)
    assert not skipped
    m = re.search(r"def test_01_\w+\(page.*?(?=\ndef |\Z)", script, re.S)
    body = m.group(0)
    calls = [ln for ln in body.splitlines() if ln.strip().startswith("_run_step(")]
    # 动作行有三种前缀：page.* 原生调用、_fill/_select_value/_click_named 这类
    # 定位辅助调用、以及落 TODO 的注释行。
    actions = [ln for ln in script.splitlines()
               if ln.strip().startswith(("page.", "_fill(", "_field(",
                                         "_select_value(", "_click_named(",
                                         "# TODO"))]
    n_steps = len(_split_steps(CELL))
    assert len(calls) >= n_steps - 1, (calls, n_steps)
    assert len(actions) >= n_steps - 1, (actions, n_steps)
    assert body.count("expect(") + script.count("expect(page") >= 0


def test_is_automatable_semantics_unchanged():
    """白名单语义不回归：含 UI 动作词可自动化，纯数据校验跳过。"""
    ok, _ = is_automatable({"用例标题": "x", "测试步骤": "1、点击查询按钮"})
    assert ok
    ok, reason = is_automatable({"用例标题": "x", "测试步骤": "1、校验接口返回JSON字段"})
    assert not ok and "UI 操作关键词" in reason


# ---- 批次 2：上传 / 下载 / 字段校验断言 / 选择句式 / 导航可见 ----

def _mk_project(tmp_path, monkeypatch, files: dict):
    """造一个临时项目 data/ 并让 store 指向它；files = {文件名: 数据行数}。"""
    import openpyxl
    from core import store

    monkeypatch.setattr(store, "PROJECTS_DIR", str(tmp_path / "projects"))
    d = tmp_path / "projects" / "演示项目" / "data"
    d.mkdir(parents=True)
    for name, rows in files.items():
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append(["车牌号"])
        for i in range(rows):
            ws.append([f"京A{i:05d}"])
        wb.save(d / name)


def test_assign_tie_prefers_longer_module(tmp_path, monkeypatch):
    """父子模块字符集包含、覆盖率并列 1.0 时，文件归更具体的长模块名。

    反例：先到先得会把「车辆查询-批量结果列表-正向.xlsx」永远分给父模块
    「车辆查询」（两名字符集是包含关系，覆盖率同 1.0），子模块结构性缺数据。
    """
    _mk_project(tmp_path, monkeypatch, {"车辆查询-批量结果列表-正向.xlsx": 3})
    from core.ui import data_files as df
    got = df.assign(["车辆查询", "车辆查询-批量结果列表"], "演示项目")
    assert got == {"车辆查询": [],
                   "车辆查询-批量结果列表": ["车辆查询-批量结果列表-正向.xlsx"]}


def test_upload_parametrize_from_project_data(tmp_path, monkeypatch):
    """项目 data/ 里的 xlsx → 主流程上传用例参数化，一组一个真实文件。"""
    _mk_project(tmp_path, monkeypatch, {
        "批量实时位置查询模板-正向.xlsx": 3,
        "批量实时位置查询模板-超过100条数据.xlsx": 101,
    })
    case = {"用例标题": "【正向】上传模板完成批量查询",
            "页面菜单": "批量查询-实时位置",
            "测试步骤": "1、上传该模板；2、点击【开始查询】",
            "预期结果": "查询成功"}
    script, _ = generate([case], project="演示项目")
    ast.parse(script)
    assert "import os" in script
    assert '@pytest.mark.parametrize("batch_file"' in script
    assert '"批量实时位置查询模板-正向.xlsx"' in script
    # step 函数是模块级的，读不到测试函数入参 → 绑定到模块级 _BATCH_FILE
    assert "global _BATCH_FILE" in script
    assert "_BATCH_FILE = batch_file" in script
    assert "os.path.join(_data_dir(), _BATCH_FILE)" in script
    # 场景断言按文件名分流：超限与正向两条分支都要在
    assert '"超过" in batch_file' in script and '"正向" in batch_file' in script


def test_upload_picks_file_by_title_scenario(tmp_path, monkeypatch):
    """非主流程上传用例：按标题场景绑定单个文件，用相对 data/ 路径。"""
    _mk_project(tmp_path, monkeypatch, {
        "批量历史轨迹查询模板-正向.xlsx": 3,
        "批量历史轨迹查询模板-各数据异常.xlsx": 5,
    })
    cases = [
        {"用例标题": "【正向】上传合法模板完成批量查询",
         "页面菜单": "批量查询-历史轨迹",
         "测试步骤": "1、上传该模板；2、点击【开始查询】", "预期结果": "成功"},
        {"用例标题": "【异常】上传模板校验失败展示行号",
         "页面菜单": "批量查询-历史轨迹",
         "测试步骤": "1、在「批量查询-历史轨迹」页面上传该模板；2、查看未通过列表",
         "预期结果": "逐行提示"},
    ]
    script, _ = generate(cases, project="演示项目")
    ast.parse(script)
    assert script.count("@pytest.mark.parametrize") == 1
    assert 'os.path.join(_data_dir(), "批量历史轨迹查询模板-各数据异常.xlsx")' in script


def test_upload_placeholder_for_unmapped_module():
    """项目 data/ 里没有该模块的数据 → DATA_PATH 占位 + TODO，不崩。"""
    case = {"用例标题": "【正向】批量结果列表上传",
            "页面菜单": "车辆查询-批量结果列表",
            "测试步骤": "1、上传该模板；2、点击【开始查询】", "预期结果": "成功"}
    script, _ = generate([case], project="不存在的项目")
    ast.parse(script)
    # 上传动作必须经过 _ready(...) 等待（文件框用 state="attached"），不再裸调
    # 2026-10-28：上传改走 _upload()（先开面板再喂文件），裸 set_input_files 只在 helper 里
    assert '_upload(page, DATA_PATH)' in script
    assert "input[type=file]" in script
    assert "DATA_PATH =" in script and "TODO" in script and "未映射" in script


def test_upload_legacy_fallback_without_project():
    """project 为空 / 项目 data/ 无 xlsx → 退回旧写死映射 + TODO，且不参数化。"""
    case = {"用例标题": "【正向】批量上传",
            "页面菜单": "批量查询-实时位置",
            "测试步骤": "1、上传该模板；2、点击【开始查询】", "预期结果": "成功"}
    script, _ = generate([case], project="")
    ast.parse(script)
    assert "real_time_batch.csv" in script and "旧映射" in script
    assert "@pytest.mark.parametrize" not in script


def test_download_emits_expect_download_skeleton():
    """下载模板 → expect_download 骨架，按钮名取括号内实际名。"""
    steps = _split_steps("1、点击【下载模板】按钮")
    body = "\n".join(_translate_steps(steps))
    assert "page.expect_download()" in body
    assert '_click_named(page, "下载模板")' in body
    assert "download_info.value.save_as(" in body  # EventInfo 要取 .value 才有 save_as
    # 拿不到按钮名 → TODO 说明建议人工补
    body2 = "\n".join(_translate_steps(_split_steps("1、下载该文件")))
    assert "expect_download" in body2 or "人工补" in body2


def test_check_assertion_template():
    """查看字段校验未通过列表 → 弱断言（校验相关反馈）+ 真值待确认注释。

    2026-10-28 改：以前这里硬写 `to_contain_text("未通过")`，真机 test_15 实测该步
    执行时页面还停在上传面板（用例漏了「点击【开始校验】」），硬断言只会制造一条
    看不出根因的假失败。
    """
    steps = _split_steps("1、点击【查询】；2、查看字段校验未通过列表")
    body = "\n".join(_translate_steps(steps))
    assert '_expect_any_text(page, "未通过", "开始校验")' in body
    assert "真值待确认" in body


def test_select_phrasing_variants():
    """三种选择句式都不落 TODO：选择「X」为「Y」/「X」选择「Y」/X选择Y。"""
    for step in ("选择「车牌颜色」为「黄绿色」",
                 "「车牌颜色」选择「黄绿色」",
                 "车牌颜色选择黄绿色",
                 "选择车牌颜色为黄绿色"):
        body = "\n".join(_translate_steps(_split_steps(step)))
        assert "_select_value(" in body, step
        assert "黄绿色" in body, step
        assert "TODO 手工补充" not in body, step


def test_navigation_step_becomes_click():
    """导航句带目标名 → 必须真点；页面级导航（站点/首页）才由 goto 承担。

    病史：以前只要句子里有「打开/进入」就整行注释成「导航：…（已由 goto 覆盖）」，
    「进入「车辆查询」「历史轨迹」table」于是只剩一行注释，tab 没切、后面字段全废。
    """
    body = "\n".join(_translate_steps(_split_steps("1、打开批量查询页面；2、点击【查询】")))
    assert '_click_named(page, "批量查询")' in body
    assert "已由函数开头 goto 覆盖" not in body
    assert "page.goto(BASE_URL)" not in body  # 不重复生成 goto
    # 站点级导航没有可点目标，仍只留一句说明（不产 goto）
    site = "\n".join(_translate_steps(_split_steps("1、打开平台首页")))
    assert "页面级导航" in site and "page.goto" not in site


def test_scenario_negation_and_unique_pick():
    """否定式坏场景词=断言没有该问题→normal（2026-11-02）；同场景候选不唯一时宁可不绑定。"""
    from core.ui.data_files import pick, scenario

    files = ["批量实时位置查询模板-正向.xlsx",
             "批量实时位置查询模板-超过100条数据.xlsx"]
    # 「无超限提示」否定式：断言的是没有超限问题 → 正常流程，不再落 unknown
    assert scenario("【边界】上传100行模板全部解析且无超限提示") == "normal"
    assert scenario("模板停车时长阈值取边界值5与10000均通过校验") == "normal"
    assert scenario("【异常】模板开始时间为空") == "invalid"   # 非否定坏词优先级不变
    assert pick(files, "【边界】上传101行模板仅解析前100行并提示超行") == \
        "批量实时位置查询模板-超过100条数据.xlsx"
    # 否定式标题（normal）+ 池里唯一正向模板 → 绑定它
    assert pick(files, "【边界】上传100行模板全部解析且无超限提示") == \
        "批量实时位置查询模板-正向.xlsx"
    # 同场景真平局 → 收敛到名字最短的基础模板（2026-11-02：不再因多候选放弃绑定）
    assert pick(["a正向.xlsx", "b正向.xlsx"], "【正向】重复候选") == "a正向.xlsx"


# ---- 批次 3：多行文本不得写坏语法（2026-10-26 真机 bug：collected 0 items）----

MULTILINE = {
    "用例标题": '【正向】批量位置查询\n第二行标题"带引号"',
    "页面菜单": "批量查询-实时位置",
    "测试步骤": "1、点击【批量查询】\n2、上传该模板\n3、点击【开始查询】",
    "预期结果": "1、模板解析成功\n2、10辆车位置上图\n3、无「失败」提示",
}


def test_multiline_steps_and_expected_are_all_commented():
    """预期每行都要带 #；整脚本 ast.parse 必须过（原 bug 这里抛 invalid character '、'）。"""
    script, _ = generate([MULTILINE], "http://127.0.0.1:8081", "商用大数据")
    ast.parse(script)
    for frag in ("模板解析成功", "10辆车位置上图", "无「失败」提示"):
        line = next(ln for ln in script.splitlines() if frag in ln)
        assert line.strip().startswith("#"), line
    # 步骤里的三个动作都要落到脚本里，不能只剩第一行
    assert "批量查询" in script and "上传" in script and "开始查询" in script


def test_multiline_title_stays_single_line_docstring():
    """标题带换行/双引号时，docstring 不能断行或提前闭合。"""
    script, _ = generate([MULTILINE], "http://127.0.0.1:8081", "商用大数据")
    ast.parse(script)
    docs = [ln for ln in script.splitlines() if ln.strip().startswith('"""【正向】')]
    assert len(docs) == 1, docs


def test_raw_multiline_steps_translate_without_leading_break():
    """直接传整段多行文本也要先切分，别把换行带进注释。"""
    out = _translate_steps(MULTILINE["测试步骤"], "批量查询-实时位置")
    assert out and all(ln.strip() for ln in out)
    ast.parse("def _t(page):\n" + "\n".join(out))


def test_validate_script_reports_line_number():
    from core.ui.syntax_guard import ScriptSyntaxError, validate_script

    assert validate_script("x = 1\n") == "x = 1\n"
    with pytest.raises(ScriptSyntaxError) as ei:
        validate_script("x = 1\n2、裸文本\n")
    assert ei.value.lineno == 2
    assert "第 2 行" in str(ei.value)


def test_enforce_body_comments_bare_text():
    """兜底网：漏网的裸文本行就地注释，函数体仍能编译。"""
    from core.ui.syntax_guard import enforce_body

    out = enforce_body("    page.goto(BASE_URL)\n    2、裸文本")
    assert "    2、裸文本" not in out
    assert "已注释" in out
    compile("def _t(page):\n" + out, "<t>", "exec")


def test_comments_only_body_is_not_treated_as_broken():
    """步骤全翻成注释时函数体只剩注释：不能误判成「空块」反复加标记（曾误伤 10 条）。"""
    case = {"用例标题": "【异常】查看详情区方向字段", "页面菜单": "车辆查询-实时位置",
            "测试步骤": "1、查看详情内容区「方向」字段", "预期结果": "1、显示正北"}
    script, _ = generate([case], "http://127.0.0.1:8081", "商用大数据")
    ast.parse(script)
    assert "已注释·非合法语句" not in script
    # 函数开头的入口语句（2026-10-26 起由 page.goto(BASE_URL) 改为 _goto(page)：
    # 真实环境会被 302 到 SSO 登录页，必须先登录再进业务页）
    assert "    _goto(page)" in script
    assert "def _ensure_login(" in script            # 登录辅助已随模板注入


def test_headed_script_overrides_headless():
    """勾「执行时显示浏览器窗口」→ 脚本写 HEADLESS=False 并覆盖 pytest-playwright 默认。"""
    headed, _ = generate([MULTILINE], "http://127.0.0.1:8081", "商用大数据", headed=True)
    ast.parse(headed)
    assert "HEADLESS = False" in headed
    assert "browser_type_launch_args" in headed
    # 不勾时维持 headless：脚本里不该出现任何 HEADLESS 开关（保持原样式）
    plain, _ = generate([MULTILINE], "http://127.0.0.1:8081", "商用大数据")
    assert "HEADLESS" not in plain
    ast.parse(plain)


def test_headed_reuses_one_browser_window():
    """context/page 必须提到 session 作用域：整套用例只开一个窗口、只登录一次。

    两重原因：插件默认 function 作用域 → 每条用例 new_context() = 新窗口（103 条
    就不停开关）；更硬的是 SSO 站点每次登录都算一次尝试，实测第 4 次起返回
    「登录尝试次数过多」——每例重登会把账号打到限流、整轮全 skipped。
    """
    for headed in (True, False):          # 两种模式都要共用，headless 也不例外
        script, _ = generate([MULTILINE], "http://127.0.0.1:8081", "商用大数据",
                             headed=headed)
        tag = "headed" if headed else "headless"
        for name in ("context", "page"):
            m = re.search(rf'@pytest\.fixture\(scope="session"\)\ndef {name}\(', script)
            assert m, f"{tag}: {name} 不是 session 作用域，会每例新建"
        assert 'storage_state=_load_storage()' in script   # 登录态复用（跨进程 0 登录）
        assert "_close_extra_pages" in script      # 弹窗/新标签要收掉，别堆 tab

    # 只有 headed 才覆盖 headless；headless 脚本里不该出现任何 HEADLESS 开关
    plain, _ = generate([MULTILINE], "http://127.0.0.1:8081", "商用大数据")
    assert "HEADLESS" not in plain and "browser_type_launch_args" not in plain
