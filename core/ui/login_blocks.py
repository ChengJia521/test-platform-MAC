"""生成脚本「登录辅助」的常量与页面探测（CORE 段）。

拼装在 core/ui/login_template.py 里做（CORE + FLOW）。拆开只为满足单文件 ≤300 行。
逐条说明见 login_template.py 的模块 docstring。
"""

CORE = '''
import time

# --------------------------------------------------------------- 登录辅助
# 被测地址常被 SPA/SSO 重定向到另一个域名的登录页；这里跟着跳转走、按语义识别账号框，
# 登不进去就立刻说明卡在哪一步（且整轮不再重试，见 _abort_page）。
TEST_USER = (os.environ.get("TEST_USERNAME") or os.environ.get("TEST_USER")
             or "").strip()
TEST_PASS = (os.environ.get("TEST_PASSWORD") or os.environ.get("TEST_PASS")
             or "").strip()

# 登录失败现场截图放这里（与 _artifacts 的 screenshots/ 同一个目录，方便一起看）。
_SCREENSHOT_DIR = os.path.join(
    os.path.dirname(os.path.abspath(globals().get("__file__") or ".")), "screenshots")
# 当前 page：_abort_page 在深层调用里，没有参数可传 page，用模块级引用取现场。
_cur_page = None

# URL 里出现这些片段就认为「还没到业务页」。callback 也算：它只是换 token 的中转。
_LOGIN_URL_HINTS = ("login", "signin", "sign-in", "logon", "sso", "oauth",
                    "authorize", "passport", "cas/", "auth/", "callback")
# 账号框的语义线索（placeholder / aria-label / 标题里的中文）
_USER_HINTS = ("用户名", "用户", "账号", "帐号", "登录名", "手机", "电话", "邮箱",
               "工号", "员工号")
_USER_ATTR_WORDS = ("username", "userid", "user_id", "loginid", "login_id", "account", "phone", "mobile", "email", "user")
# 这些框不是账号框（Casdoor 的「应用」「组织」就属此类，且 id 里带 login 极易误中）
_NOT_USER_WORDS = ("application", "organization", "tenant", "namespace", "captcha",
                   "verify", "vcode", "smscode", "search", "keyword", "query",
                   "应用", "组织", "租户", "验证码", "校验码", "搜索", "查询", "筛选")
_SUBMIT_TEXTS = ("登录", "登 录", "立即登录", "授权", "确认授权", "同意授权", "同意并登录", "确定", "下一步", "提交")


def _cur_url(page) -> str:
    """当前地址；页面跳转途中读不到时返回空串而不是抛。"""
    try:
        return page.url or ""
    except Exception:
        return ""


def _pwd_visible(page) -> bool:
    """有没有可见的密码框——判断登录页最硬的证据。"""
    try:
        return page.locator('input[type="password"]:visible').count() > 0
    except Exception:              # 页面导航中 / 已关闭
        return False


def _has_content(page) -> bool:
    """主体有没有渲染出文字（Vue 空壳 <div id="app"></div> 不算）。"""
    try:
        return len(page.locator("body:visible").inner_text(timeout=1000).strip()) > 3
    except Exception:
        return False


def _is_login_url(url: str) -> bool:
    """整段子串匹配会把业务页误判成登录页（2026-11-16 实测：路由 /system/log/
    logininfor=登录日志页，URL 含 "login" 子串 → _wait_landing 判「在登录链路」
    死等密码框 30 秒 → 侦察整轮 _Skip 停）。改成只看**路径段**：hint 必须等于
    完整段（或段以 hint 开头且是词面本身，如 /login?redirect=）。
    sso/oauth/cas/ 这类跨段线索仍按子串——它们本来就出现在自己那一段里。"""
    low = (url or "").lower()
    rest = low.split("?", 1)[0].split("#", 1)[0]
    rest = rest.partition("://")[2] if "://" in rest else rest
    host, _, path = rest.partition("/")
    # host 级线索按子串（鉴权站域名如 sso.example.com、cas-server.x 不会当业务 host）
    if any(h in host for h in _LOGIN_URL_HINTS):
        return True
    segs = path.split("/")
    # 路径级只认完整段：logininfor / login_log 这类业务路由名含 login 子串，
    # 子串匹配会把业务页判成登录页（见上面 docstring 的实测事故）
    return any(seg in _LOGIN_URL_HINTS for seg in segs)


# SSO / 统一登录门户的入口词：这些按钮点了会跳到另一套账号体系（门户），
# 拿业务账号去登门户只会「用户名或密码错误」并触发限流，必须排除。
# 都是通用鉴权措辞，不含任何项目名。
_SSO_WORDS = ("统一登录", "单点登录", "sso", "oauth", "扫码", "钉钉", "注册")


def _looks_auth_error(page) -> bool:
    """当前页是不是「认证回环/错误页」——这种页有内容、URL 也稳定，容易被误判成业务页。

    实测形态（2026-11-13 冷链）：/idaas/error?idaas_error=loop&redirect=…，
    正文只有「登录返回后尚未建立有效身份」+「重新前往 IDAAS 登录」。判据只认
    通用的「error + loop」回环特征，不认任何产品名：URL 里同时出现 error 与 loop
    即视为认证回环。有配置登录地址时由 _goto 改走应用自己的登录页。
    """
    u = _cur_url(page).lower()
    return "error" in u and "loop" in u


# 落到业务页要「地址连续 N 次采样不变」才算数。未登录时给足 8 次（≈2.4 秒）：
# SPA 从 8086/ 起跳时先渲染空壳，过 1~3 秒才被路由守卫踢到 SSO，判早了后面
# 每条用例都会在登录页上空等 30 秒。本次会话已登录过则只需 0.6 秒。
_APP_SETTLE = 8
_APP_SETTLE_FAST = 4
_LOGIN_OK = []          # 本次会话已成功登录（context 是 session 级，登录只做一次）


def _has_captcha(page) -> bool:
    """登录页要人肉识别的验证码/二次验证——自动登录不可能过，早点说清楚。

    只认**可见**的控件：不少系统在 DOM 里预埋隐藏的验证码容器，一误判就会把
    本来能自动登录的页面直接判死。
    """
    for sel in ('input[placeholder*="验证码"]:visible',
                'input[placeholder*="校验码"]:visible',
                'input[name*="captcha"]:visible',
                'img[src*="captcha"]:visible'):
        try:
            if page.locator(sel).count():
                return True
        except Exception:
            continue
    return False


def _page_hint(page, limit: int = 120) -> str:
    """抓一段页面文字放进 skip 原因里——登录失败时用户最想知道站点在报什么。"""
    try:
        txt = " ".join(page.locator("body").inner_text(timeout=3000).split())
    except Exception:
        return ""
    return (txt[:limit] + "…") if len(txt) > limit else txt


# 登录失败只尝试一次，之后整轮跳过：每试一次都算一次尝试，实测第 4 次起
# 服务端就返回「登录尝试次数过多，请 12 分钟后重试」，越试越锁。
_LOGIN_ABORT = []


def _snap(page, tag: str = "fail") -> str:
    """失败现场截图，返回路径（失败返回空串）：没图的时候只能靠猜停在哪个界面。"""
    try:
        os.makedirs(_SCREENSHOT_DIR, exist_ok=True)
        path = os.path.join(_SCREENSHOT_DIR, "%s_%s.png" % (tag, time.strftime("%H%M%S")))
        if page is not None:
            page.screenshot(path=path, full_page=True)
            return path
    except Exception:                       # noqa: BLE001
        pass
    return ""


def _abort_page(reason: str) -> None:
    """记录首次登录失败原因，后续用例直接跳过（不再重复登录、不再加重限流）。

    跳过前先截一张图：登录链失败时「页面停在哪个界面」是唯一线索（是 Casdoor
    authorize 还是被弹回登录页、有没有报错提示），没有图只能远程猜。
    """
    shot = _snap(_cur_page, "login")
    if not _LOGIN_ABORT:
        _LOGIN_ABORT.append(reason + (f"（现场截图：{shot}）" if shot else ""))
    pytest.skip(_LOGIN_ABORT[0])


def _wait_stable(page, timeout: int = 5000) -> None:
    """等跳转链走完（URL 连续两次采样一致）。登录页常是 8086/ → /login → 跨域 oauth
    连环跳，填到一半被导航重置的话值会全空、点提交毫无反应。宁可多等 0.6 秒。"""
    deadline, last = time.time() + timeout / 1000.0, None
    while time.time() < deadline:
        cur = _cur_url(page)
        if cur and cur == last:
            return
        last = cur
        page.wait_for_timeout(300)


def _wait_landing(page, timeout: int = 30000) -> str:
    """等跳转链落定，返回 "login"（要登录）/ "app"（已在业务页）/ "unknown"。

    判据顺序不能换：
    1. 有可见密码框 → login（最硬的证据）；
    2. URL 已进登录相关路径 → 继续等密码框（Casdoor 渲染实测 2.8 秒）；
    3. 地址连续 N 次采样不变 **且** 页面有内容 → app。

    第 3 条必须带「连续稳定」。旧实现只要 URL 不含 login 就立刻判 app：SPA 从
    8086/ 起跳时先渲染空壳（URL 仍是 /，内容非空），于是「没登录却以为登录好了」，
    之后每条用例都在登录页上空等 30 秒——2026-10-27 实测 103 条里 78 条这样废掉。
    """
    settle = _APP_SETTLE_FAST if _LOGIN_OK else _APP_SETTLE
    deadline = time.time() + timeout / 1000.0
    stable, last = 0, ""
    while True:
        if _pwd_visible(page):
            return "login"
        url = _cur_url(page)
        if url and _is_login_url(url):
            stable = 0                     # 已在登录链路上，继续等密码框
        elif url and url == last and _has_content(page):
            stable += 1
            if stable >= settle:
                return "app"
        else:
            stable = 0
        last = url
        if time.time() >= deadline:
            return "login" if _is_login_url(_cur_url(page)) else "unknown"
        page.wait_for_timeout(300)
'''
