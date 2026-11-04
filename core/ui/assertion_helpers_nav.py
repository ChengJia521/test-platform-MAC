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
'''
