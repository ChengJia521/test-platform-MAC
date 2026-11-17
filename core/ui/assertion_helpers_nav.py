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


def _expect_recent_rows(page, months=3, timeout=20000):
    """近 N 个月窗口：表体每行的日期都不早于「今天 − N 个月」。

    真值本身就是日期比较，与项目无关；列名（生成日期/更新时间/创建时间）是
    项目叫法，所以**不锁列名**，按行扫通用日期写法（2026-08-01 / 2026/8/1 /
    2026年8月1日）。一行解析不出日期就跳过；整表一条日期都没有 → 报「数据
    缺口」，不判通过——空结果最容易被误当成合规。
    """
    import calendar as _cal
    import datetime as _dt
    today = _dt.date.today()
    y, m = today.year, today.month - int(months)
    while m <= 0:
        m += 12
        y -= 1
    cutoff = _dt.date(y, m, min(today.day, _cal.monthrange(y, m)[1]))
    pat = re.compile(r"(20\\d{2})\\s*[-/.年]\\s*(\\d{1,2})\\s*[-/.月]\\s*(\\d{1,2})")
    sel = ("table:not(.u-date-table):not([class*=date-table]) tbody tr, "
           ".u-table__body tr, .el-table__body tbody tr, .ant-table-tbody tr")
    seen, bad = 0, []
    for _ in range(int(timeout / 500)):
        try:
            texts = page.locator(sel).all_inner_texts()
        except Exception:                      # noqa: BLE001  元素 detach 时重采
            texts = []
        seen, bad = 0, []
        for txt in texts:
            for gy, gm, gd in pat.findall(txt):
                try:
                    d = _dt.date(int(gy), int(gm), int(gd))
                except ValueError:             # 2026-13-45 这类脏日期不算证据
                    continue
                seen += 1
                if d < cutoff:
                    bad.append(" ".join(txt.split())[:60])
                    break
        if seen:
            break
        page.wait_for_timeout(500)
    if not seen:
        raise AssertionError("【数据缺口】表格里没有可解析的日期，无法取证近 %s 个月窗口"
                             "（页面可能没渲染日期列，需人工按截图核对）" % months)
    if bad:
        raise AssertionError("有 %d 行日期早于 %s（近 %s 个月窗口外）：%s"
                             % (len(bad), cutoff, months, " | ".join(bad)))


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
