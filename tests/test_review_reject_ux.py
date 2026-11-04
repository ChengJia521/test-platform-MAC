"""审核页「打回」交互回归：行内面板，不依赖浏览器对话框。

背景：旧实现用 prompt() 收打回原因。prompt 有两个硬伤——不能输入多行，
且浏览器一旦拦截对话框就静默返回 null，用户点了毫无反应（真实报障即此）。
现在改为行内展开 textarea + 确认/取消，点击必有可见反馈。
"""
import os
import sys

import pytest

sys.path.insert(0, ".")
import web.app2 as app
from web import case_jobs

# 3 条：P0 必审、干净 P1 自动过、含 T-xx 占位的 P1 必审。
CASES = [
    {"用例标题": "【正向】默认选中实时位置标签页", "前置条件": "已登录",
     "测试步骤": "1、进入查询页", "预期结果": "实时位置选中", "优先级": "P0",
     "备注": "", "页面菜单": "车辆查询", "测试结果": "", "截图": ""},
    {"用例标题": "【边界】时段默认填充近24小时", "前置条件": "已登录",
     "测试步骤": "1、查看时段", "预期结果": "默认近24小时", "优先级": "P1",
     "备注": "", "页面菜单": "车辆查询", "测试结果": "", "截图": ""},
    {"用例标题": "【异常】无实时位置时提示", "前置条件": "已登录",
     "测试步骤": "1、查询无位置车辆", "预期结果": "T-01 待确认", "优先级": "P1",
     "备注": "T-01 待确认", "页面菜单": "车辆查询", "测试结果": "", "截图": ""},
]
JID = "j_test_reject_ux"


@pytest.fixture(scope="module")
def review_html():
    """渲染一次审核页（只读渲染，不提交保存、不写任何数据文件）。"""
    case_jobs._JOBS[JID] = {
        "id": JID, "project": "_test_打回交互", "kind": "ui", "keys": ["3.1.1"],
        "status": "done", "steps": [], "cases": CASES,
        "quality": {"clean": 3, "total": 3,
                    "flagged": [{"idx": 2, "issues": {"占位待确认": ["含 T-01 占位"]}}]},
        "count": 3, "end_reason": "normal", "error": "", "started": 0}
    yield app.view_cases_result({"jid": [JID]})
    case_jobs._JOBS.pop(JID, None)


@pytest.fixture
def cleanup_test_project():
    """保存类测试的产物兜底清理（失败也留不下脏数据）。"""
    yield
    import shutil
    import core.store as store
    shutil.rmtree(os.path.join(store.ROOT, "data", "projects", "_test_契约"),
                  ignore_errors=True)


def test_reject_opens_inline_panel_no_prompt(review_html):
    """点「打回」只是展开行内面板；script 里禁止再出现 prompt(。"""
    assert 'onclick="reject(0)"' in review_html          # 触发按钮还在
    assert 'id="rj0"' in review_html                     # 行内原因面板
    assert 'id="rjt0"' in review_html                    # 多行输入框
    assert 'onclick="confirmReject(0)"' in review_html   # 确认
    assert 'onclick="cancelReject(0)"' in review_html    # 取消
    js = review_html[review_html.index("function reject"):]
    js = js[:js.index("</script>")]
    assert "prompt(" not in js, "打回不允许再依赖浏览器 prompt"
    assert "function applyReject" in js                  # 应用打回的落地逻辑


def test_reject_panel_markup_per_case(review_html):
    """每条待审用例都有自己的面板（P0 与存疑 P1 各一份）。"""
    assert review_html.count('class="rejbox"') == 2      # 2 条待审
    assert 'id="rjt0"' in review_html and 'id="rjt2"' in review_html


def test_save_still_reads_reject_field(cleanup_test_project, monkeypatch):
    """保存端契约不变：reject_{i} 隐藏域 → 不进文件 + 进反馈库 + 起单条补生成。

    与 test_abcd_changes 里同语义断言重复也无妨——这里是「改造后没破坏
    后端契约」的锚点，改 UX 很容易顺手把字段名改掉。
    """
    # 反馈库是用户真实资产，测试只验证「会调用、参数对」，不真写。
    fb = []
    monkeypatch.setattr(app, "add_feedback",
                        lambda **kw: fb.append(kw))
    # 补生成会真跑模型，测试里只验证「被正确发起」，不起后台线程。
    created = []

    def _fake_create(*args, **kw):
        created.append((args, kw))
        return "j_fake_regen"

    monkeypatch.setattr(app.case_jobs, "create", _fake_create)

    class _Form:
        def __init__(self, flat):
            self.flat = flat

        def getfirst(self, k, d=None):
            return self.flat.get(k, d)

    # job 不存在（过期）→ 走表单兜底路径，同样不该崩。
    form = _Form({"jid": "j_not_exist", "project": "_test_契约", "kind": "ui",
                  "n": "2", "cols": "用例标题,优先级",
                  "confirmed": "0", "auto_pass": "",
                  "c_0_用例标题": "用例甲", "c_0_优先级": "P0",
                  "c_1_用例标题": "用例乙", "c_1_优先级": "P1",
                  "reject_1": "预期不可判定"})
    out = app.view_cases_save(form)
    text = out if isinstance(out, str) else str(out)
    # 有打回 → 不再直接「保存成功」，而是「审核未完成」并自动起补生成。
    assert "审核未完成" in text
    assert "已发起 1 条单条补生成" in text
    # 打回项应以 (标题, 原因) 进反馈库；通过的用例不进。
    # project 也在参数里：反馈按项目分文件，写错项目等于污染别的项目
    assert fb == [{"title": "用例乙", "reason": "预期不可判定",
                   "chapter": "", "priority": "P1",
                   "project": "_test_契约"}], fb
    # 补生成契约：只一条、带 regen_ctx、轮次从 1 开始。
    assert len(created) == 1, created
    ctx = created[0][1]["regen_ctx"]
    assert ctx["title"] == "用例乙" and ctx["round"] == 1, ctx
    assert "单条补生成（第 1 轮）" in created[0][0][2]
