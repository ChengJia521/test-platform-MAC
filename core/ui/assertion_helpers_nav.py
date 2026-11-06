"""导航/查询类断言用到的运行时 helper（生成脚本 header 注入）。

单独成文件：assertion_types.py 已接近 300 行红线，且这组 helper 与「类型判定」
无关——它执行的是「查询有反馈」这一条运行期语义。
"""

NAV_HELPERS = '''

def _expect_query_ok(page, timeout=60000):
    """查询有反馈：结果区/空态/反馈弹层任一成立，且失败类文案不出现。

    三条实现要点，都是真机踩出来的：
    ① 结果区与空态必须**并行**等（`or_`）。串行等的话，无数据的页面要先把
       结果区的 timeout 白等满再去看空态，一条用例多花一分钟。
    ② 反馈也可以是**弹层/抽屉**：异步任务型查询（批量提交后后端排队）不在
       页面表格里出结果，而是弹一个结果反馈面板。弹层是通用结构，不是某个
       业务的文案，所以并进选择器是安全的。
    ③ 失败文案的断言放在最后：先确认「有反馈」，再说「反馈里没有失败」，
       顺序反了会把「还在处理中」直接判成失败。
    """
    hit = page.locator(
        "table:visible, tbody tr:visible, [class*='result']:visible, "
        "canvas:visible, [role='dialog']:visible, [class*='dialog']:visible, "
        "[class*='modal']:visible, [class*='drawer']:visible").or_(
        page.get_by_text(re.compile("暂无|无数据|无记录|未查询到|未找到")))
    expect(hit.first).to_be_visible(timeout=timeout)
    expect(page.locator("body")).not_to_contain_text(
        re.compile("查询失败|查询异常|请求超时|系统错误|网络异常"))


def _expect_validation_tip(page, timeout=10000):
    """取值被拒绝时**页面上看得见的东西**：某处出现校验类反馈。

    为什么需要它（2026-11-06）：补全器产出「超出允许范围，该取值被拒绝」这类
    预期，句子是真的，但没给执行人落点——页面上哪块算"被拒绝"？评审只能问
    用例作者。判据取两类通用信号：
    ① 结构：带 error/invalid/danger 类名的节点、alert 角色
       （组件库的校验提示基本都落在这几种上）；
    ② 文案：通用校验措辞（不能/不得超过/请输入/无效/错误/范围）。
    两者都不认业务名词，换项目照样成立。
    """
    hit = page.locator(
        "[class*='error']:visible, [class*='invalid']:visible, "
        "[class*='danger']:visible, [role='alert']:visible, "
        "[class*='tip']:visible").or_(
        page.get_by_text(re.compile("不能|不得超过|不得超过|请输入|无效|错误|取值范围")))
    expect(hit.first).to_be_visible(timeout=timeout)


def _expect_page_ready(page, timeout=15000):
    """页面可用：真的加载完了，而且没崩。

    「页面加载完成」写在预期里，执行人只能靠肉眼——判据取三件事：网络空闲
    （否则截图拍到的是 loading）、页面上有**可操作控件**（不是白屏）、没有错误
    类文案。不认任何业务文案。

    不写「body 可见」那种断言：body 永远可见，是恒真判断
    （`test_ui_assertion_nav` 专门堵这条）。
    """
    page.wait_for_load_state("networkidle", timeout=timeout)
    expect(page.locator(
        "button:visible, input:visible, a:visible, [role='tab']:visible, "
        "table:visible").first).to_be_visible(timeout=timeout)
    expect(page.locator("body")).not_to_contain_text(
        re.compile("系统错误|应用异常|加载失败|页面不存在|500 Server"))
'''
