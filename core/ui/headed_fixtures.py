"""注入生成脚本的夹具块：整套用例共用一个窗口 / 一个登录态。

从 ``script_generator.py`` 拆出（单文件 ≤300 行约定）。这里两个常量：

``SHARED_BLOCK``（**所有模式都注入**）
    pytest-playwright 的 ``browser`` 是 session 作用域，``context`` / ``page`` 却是
    function 作用域 —— 每条用例 ``new_context()`` 就是一个新窗口。103 条用例 =
    103 次开窗关窗（2026-10-26 用户实测「浏览器一直反复开关」）。提到 session
    作用域后整套只开一次，每条用例由 ``_goto()`` 重新导航回业务页。

    **不只是为了少开窗口**：这套环境走 Casdoor SSO，每次登录都算一次尝试，实测
    第 4 次起就被服务端拒绝（``{"status":"error","msg":"登录尝试次数过多，请 12 分钟
    后重试"}``）。103 条例句各登一次会把账号打到限流、整轮全失败 —— 共用一个
    context 是让「登录只做一次」的前提，headless 也必须共用。

``HEADED_BLOCK``（仅 headed 注入）
    覆盖 pytest-playwright 默认的 headless，让浏览器真开窗口。

代价（明确写在这里，别让人误用）：用例之间共享 cookie/localStorage，隔离性不如
每例独立浏览器；失败截图也拿不到（插件的产物记录器是 function 作用域的私有夹具，
session 夹具取不到，headed 下本来就靠肉眼在看）。
"""

__all__ = ["SHARED_BLOCK", "HEADED_BLOCK", "ARTIFACT_BLOCK", "STORAGE_HELPERS"]

SHARED_BLOCK = '''
# 整套用例共用一个 BrowserContext + 一个 Page：少开关窗口，更重要的是
# 「SSO 登录只做一次」——每例重登会把账号打到服务端限流。
# 2026-10-28 起 context 带持久化登录态（UI_STORAGE_STATE）：跨进程也只登一次。
@pytest.fixture(scope="session")
def context(browser, browser_context_args):
    ctx = browser.new_context(storage_state=_load_storage(),
                              **browser_context_args)
    yield ctx
    ctx.close()


@pytest.fixture(scope="session")
def page(context):
    """同一个 Page 跑完全部用例；_goto() 负责每例重新导航回入口页。

    测试里不要 page.close()：那会让后续用例全部报「page has been closed」。
    """
    pg = context.new_page()
    # 统一超时：默认 30s，单条用例里不再各处写死不同的魔法值。
    pg.set_default_timeout(30000)
    return pg


@pytest.fixture(autouse=True)
def _close_extra_pages(context, page):
    """收掉上一条用例留下的弹窗/新标签，别让一个窗口里堆一片 tab。"""
    yield
    for extra in list(context.pages):
        if extra is page:
            continue
        try:
            extra.close()
        except Exception:
            pass

'''

HEADED_BLOCK = '''
HEADLESS = False  # 执行时显示 Chromium 窗口（headed）


@pytest.fixture(scope="session")
def browser_type_launch_args(browser_type_launch_args):
    """覆盖 pytest-playwright 默认的 headless，让浏览器真开窗口（调试用）。"""
    return {**browser_type_launch_args, "headless": HEADLESS}

'''

# 失败现场（**所有模式都注入**）：pytest-playwright 的截图记录器是 function 作用域
# 的私有夹具，而我们为了「SSO 只登一次」把 page 提到了 session 作用域，插件拿不到
# 它 → 失败时一张图都没有，只能靠人去猜。这里自己实现一份：
#   1) 失败自动截图到 screenshots/<用例名>__<时分秒>.png（整页，文件名带用例名+时间戳）
#   2) 挂 page.on("console") 收集浏览器报错，失败时连同截图路径一起打印
#   3) 失败时把「这一步是 CSS 兜底猜的」也打出来（_CSS_FALLBACKS）
ARTIFACT_BLOCK = '''
SCREENSHOT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "screenshots")
_CONSOLE = []          # 当前用例的浏览器控制台报错（失败时打印，成功时清空）


@pytest.fixture(autouse=True)
def _artifacts(request, page):
    """失败现场三件套：截图 + console 报错 + CSS 兜底清单。

    用 session 作用域的 page 也能拿到失败信号：靠 pytest_runtest_makereport
    把结果挂在 request.node.rep_call 上（见下面的钩子）。
    """
    _CONSOLE.clear()
    _CSS_FALLBACKS.clear()

    def _on_console(msg):
        try:
            if msg.type in ("error", ):
                _CONSOLE.append("[%s] %s" % (msg.type, str(msg.text)[:300]))
        except Exception:
            pass

    page.on("console", _on_console)
    try:
        page.set_default_timeout(_TIMEOUT_ACTION)
    except Exception:
        pass
    yield
    try:
        page.remove_listener("console", _on_console)
    except Exception:
        pass
    rep = getattr(request.node, "rep_call", None)
    if rep is None or not rep.failed:
        return
    name = re.sub(r"[^\\w\\u4e00-\\u9fff.-]+", "_", request.node.name)[:60]
    path = ""
    try:
        os.makedirs(SCREENSHOT_DIR, exist_ok=True)
        path = os.path.join(SCREENSHOT_DIR, "%s__%s.png" % (name, time.strftime("%H%M%S")))
        page.screenshot(path=path, full_page=True)
        print("\\n[失败截图] %s" % path)
    except Exception as e:                     # noqa: BLE001
        print("\\n[失败截图生成失败] %s: %s" % (type(e).__name__, e))
    if _CONSOLE:
        print("[浏览器 console 报错] %d 条（最近 10 条）：" % len(_CONSOLE))
        for line in _CONSOLE[-10:]:
            print("   " + line)
    if _CSS_FALLBACKS:
        print("[fallback-css] 本次用 CSS 兜底的按钮：%s（语义定位未命中，建议补映射表）"
              % "、".join(sorted(set(_CSS_FALLBACKS))))
    if path:
        try:
            with open(path + ".txt", "w", encoding="utf-8") as f:
                f.write((rep.longreprtext or "") + "\\n")
                f.write("\\n".join(_CONSOLE))
        except Exception:
            pass


@pytest.hookimpl(hookwrapper=True, tryfirst=True)
def pytest_runtest_makereport(item, call):
    """把每个阶段的结果挂到 item 上，供 session 作用域的 _artifacts 读失败状态。"""
    outcome = yield
    rep = outcome.get_result()
    setattr(item, "rep_" + rep.when, rep)

'''
