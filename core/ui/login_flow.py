"""生成脚本「登录辅助」的填表、登录确认与导航（FLOW 段）。

依赖 CORE 段里的常量与探测函数（_pwd_visible / _cur_url / _wait_landing …），
两段在 LOGIN_HELPERS 里顺序拼接后同处一个命名空间。
"""

FLOW = '''def _find_user_box(page):
    """按语义给可见文本框打分选账号框；命中「应用/组织/验证码」等词的直接排除。"""
    boxes, cands = page.locator("input:visible"), []
    for i in range(boxes.count()):
        el = boxes.nth(i)
        try:
            itype = (el.get_attribute("type") or "text").lower()
            if itype not in ("text", "email", "tel", "number"):
                continue
            attrs = " ".join((el.get_attribute(a) or "") for a in
                             ("id", "name", "placeholder", "aria-label", "title"))
        except Exception:
            continue
        low = attrs.lower()
        if any(w in low for w in _NOT_USER_WORDS):
            continue
        score = 3 if any(w in attrs for w in _USER_HINTS) else 0
        if any(w in low for w in _USER_ATTR_WORDS):
            score += 2
        if itype == "email":
            score += 2
        cands.append((score, i, el))
    if not cands:
        return None
    cands.sort(key=lambda x: (-x[0], x[1]))
    return cands[0][2]


def _click_submit(page) -> bool:
    """提交登录：先语义 submit，再按文案点按钮/链接。"""
    for sel in ('button[type="submit"]', 'input[type="submit"]'):
        loc = page.locator(sel)
        try:
            if loc.count() and loc.first.is_visible():
                loc.first.click()
                return True
        except Exception:
            continue
    for text in _SUBMIT_TEXTS:
        for sel in (f'button:has-text("{text}")', f'a:has-text("{text}")',
                    f'[role="button"]:has-text("{text}")'):
            loc = page.locator(sel)
            try:
                if not (loc.count() and loc.first.is_visible()):
                    continue
                # 跳过 SSO/统一登录门户入口：那是另一套账号体系，点了只会登错地方。
                try:
                    label = (loc.first.inner_text() or "").lower()
                except Exception:
                    label = ""
                if any(w in label for w in _SSO_WORDS):
                    continue
                loc.first.click()
                return True
            except Exception:
                continue
    return False


def _fill_login(page) -> str:
    """填表并提交，返回 "ok" / "no-form" / "rejected"。

    两个真实的坑：① 密码框刚 visible 时 React 的 onFinish 还没绑好，fill 的值只在
    DOM 里，点「立即登录」一声不响、页面无报错；② 填到一半还在 /login→oauth 连环跳，
    导航会把输入清空。对策：先等 URL 稳定；点完 4 秒没发出提交请求就重填重点。
    """
    posted = []
    def _watch(req):
        if req.method.upper() in ("POST", "PUT", "PATCH"):
            posted.append(req.url)
    page.on("request", _watch)
    try:
        # 配置驱动显式登录：env_profile.login 配了 password_selector 时走此分支，
        # 立即填密码并点提交，规避「SPA 把登录页重定向到 SSO 登录页」的时序窗口
        # （自定义登录按钮只在重定向前短暂有效）。无配置则走下方语义流（Casdoor 等）。
        # 全程零项目词：是否启用、用哪个选择器，只由配置决定。
        _cfg = globals().get("LOGIN_CFG") or {}
        _p_sel = _cfg.get("password_selector")
        if _p_sel:
            try:
                _wait_stable(page, timeout=1000)
                _pwd = page.locator(_p_sel).first
                if not (_pwd.count() and _pwd.is_visible()):
                    return "no-form"
                _u_sel = _cfg.get("username_selector")
                if _u_sel and TEST_USER:
                    try:
                        page.locator(_u_sel).first.fill(TEST_USER)
                    except Exception:
                        pass
                _pwd.fill(TEST_PASS)
                _s_sel = _cfg.get("submit_selector")
                if _s_sel:
                    page.locator(_s_sel).first.click()
                else:
                    _click_submit(page)
                if _wait_logged_in(page, timeout=8000):
                    return "ok"
                if _has_captcha(page):
                    return "captcha"
                return "rejected"
            except Exception:
                return "no-form"
        for wait_ms in (8000, 15015):
            _wait_stable(page)
            # 验证码/二次验证：自动登录过不去，直接上报，不要白填两次把账号刷到限流。
            if _has_captcha(page):
                return "captcha"
            try:
                page.locator('input[type="password"]:visible').first.wait_for(
                    state="visible", timeout=20000)
            except Exception:
                return "no-form"
            pwd = page.locator('input[type="password"]:visible').first
            user = _find_user_box(page)
            try:
                if user is not None:
                    user.fill(TEST_USER)
                pwd.fill(TEST_PASS)
            except Exception:
                continue
            if not _click_submit(page):
                try:
                    pwd.press("Enter")
                except Exception:
                    return "no-form"
            for _ in range(14):            # 最多 4 秒，看有没有真的发出提交请求
                if posted or not _pwd_visible(page):
                    break
                page.wait_for_timeout(300)
            if not posted and _pwd_visible(page):
                continue                   # 点了却什么都没发生 → 立刻重填重试
            if _wait_logged_in(page, timeout=wait_ms):
                return "ok"
            if _has_captcha(page):         # 第一次失败后才弹出验证码的系统也认
                return "captcha"
        return "rejected"
    finally:
        page.remove_listener("request", _watch)


def _wait_logged_in(page, timeout: int = 30000) -> bool:
    """等登录生效：**密码框消失并保持消失**即成功。

    不能用 URL 判断——Casdoor 登录成功后 page.url 仍停在
    .../login/oauth/authorize?state=xxx，而 DOM 已经换成业务页了。
    连续两次采样都看不到密码框才算数，避开跳转途中的瞬时空白。
    """
    deadline, had, gone = time.time() + timeout / 1000.0, _pwd_visible(page), 0
    while time.time() < deadline:
        if _pwd_visible(page):
            had, gone = True, 0
        elif had:
            gone += 1
            if gone >= 2:
                try:
                    page.wait_for_load_state("load", timeout=5000)
                except Exception:
                    pass
                return True
        page.wait_for_timeout(300)
    return False


# 登录熔断上限：验收口径是「全流程 ≤1 次」（storage_state._LOGIN_EVENTS 注释）。
# 超过 3 次 = 登录链系统性失效（会话短、态没存住、限流中），继续每条用例重登
# 只会把账号打进限流黑洞（真机 2026-11-15 实测 99 次登录尝试）。第 3 次起
# 熔断 skip 全部剩余用例，把问题暴露在第一分钟而不是烧光额度。
_LOGIN_MAX = 3


def _ensure_login(page) -> None:
    """在登录页就登录：没凭证 / 有验证码 / 填不进去 / 登不上，分别说明卡在哪。"""
    if _LOGIN_ABORT:
        pytest.skip(_LOGIN_ABORT[0])
    if len(_LOGIN_EVENTS) >= _LOGIN_MAX:
        pytest.skip("登录链失效熔断：本轮已登录 %d 次（口径 ≤1）。"
                    "多为会话过期快/登录态没存住，继续重登只会触发站点限流，"
                    "请检查 storage_state 与站点会话时长" % len(_LOGIN_EVENTS))
    if not (TEST_USER and TEST_PASS):
        _abort_page("该地址需要登录，但未提供账号：请在 UI 自动化第 3 步填写测试账号"
                    f"与密码（当前停留 {_cur_url(page)}）")
    result = _fill_login(page)
    if result == "captcha":
        _abort_page("登录页需要验证码/二次验证，自动登录无法通过：请勾选「执行时显示"
                    "浏览器窗口」手动登录一次后重跑，或换用免验证码的测试账号"
                    f"（当前停留 {_cur_url(page)}）")
    if result != "ok":
        _abort_page(("登录页没找到可用的密码框或提交按钮，无法自动登录" if result == "no-form"
                     else "账号密码已提交但未通过（账号密码错误、需验证码或限流）："
                          + _page_hint(page))
                    + f"（当前停留 {_cur_url(page)}）")
    _LOGIN_OK.append(True)          # 本次会话已登录：后续 _wait_landing 不再长等
    _LOGIN_EVENTS.append(time.strftime("%H:%M:%S"))
    # 重登成功也要刷新落盘：只在第一次存的话，会话过期后 storage 是坏态，
    # 每条用例都要先撞一次「跳回登录页」才重登（真机 2026-11-15 实测）。
    print("[login] 第 %d 次执行登录（登录态=%s）"
          % (len(_LOGIN_EVENTS), "复用失败，重登" if _STORAGE_LOADED else "全新"))
    _save_storage(page.context)     # 登录态落盘：下次起跑不再登（UI_STORAGE_STATE）


def _settle_after_login(page, timeout: int = 20000) -> None:
    """登录成功后等业务站自己 302 回业务页——写 token 就在这一步。

    踩过：login 一成功就急着 goto(BASE_URL)，把 /login/callback 换 token 的过程打断，
    token 没落进 localStorage，下一条用例又得重登（实测 5 条登录 2 次；第 4 次起限流）。
    """
    try:
        page.wait_for_load_state("load", timeout=timeout)
    except Exception:
        pass
    deadline, quiet = time.time() + timeout / 1000.0, 0
    while time.time() < deadline:
        quiet = quiet + 1 if (not _pwd_visible(page) and _has_content(page)) else 0
        if quiet >= 3:                 # 连续 3 次采样都稳定 = 已落定
            return
        page.wait_for_timeout(300)


def _goto(page, url: str = "") -> None:
    """打开被测地址并确保登录：跟随 SPA/SSO 跳转，落在登录页就登录，等它自己回业务页。

    失败（打不开 / 打不开又没登录框）一律先截图再报错：登录链的现场就是一切，
    没有图只能远程猜「停在 Casdoor 还是被弹回登录页」。
    """
    global _cur_page
    _cur_page = page                 # 供 _abort_page 取现场
    target = url or BASE_URL
    try:
        page.goto(target, wait_until="domcontentloaded", timeout=60000)
        state = _wait_landing(page)
    except Exception as e:           # noqa: BLE001  网络/证书/超时都算「打不开」
        shot = _snap(page, "goto")
        raise AssertionError(
            "打开 %s 失败：%s: %s%s"
            % (target, type(e).__name__, e,
               ("（现场截图：%s）" % shot) if shot else "")) from None
    _cfg = globals().get("LOGIN_CFG") or {}
    _login_url = str(_cfg.get("url") or "").strip()
    # 入口地址（根路径）常被重定向到 SSO/IDAAS 门户；门户与业务站是两套账号体系，
    # 拿业务账号去登门户只会失败 + 限流。配了应用自己的登录地址就改走它。
    _need_login = (state != "app") or _looks_auth_error(page)
    if _need_login and _login_url \
            and _login_url.lower() not in _cur_url(page).lower():
        try:
            page.goto(_login_url, wait_until="domcontentloaded", timeout=60000)
            state = _wait_landing(page)
        except Exception:              # noqa: BLE001  打不开就按原兜底报错
            pass
    if state == "app" and not _looks_auth_error(page):
        return
    if state == "login" and _STORAGE_LOADED and not _LOGIN_OK:
        # 带着持久化登录态却被踢回登录页 = 态已失效：删掉重登，别空跑一轮。
        _drop_storage("跳回登录页，会话过期")
    if state == "unknown":
        _abort_page(f"打开 {target} 后既没出现登录框、也没渲染出页面内容，"
                    f"请确认地址可访问（当前停留 {_cur_url(page)}）")
    _ensure_login(page)            # 失败会 skip，不会往下走
    _settle_after_login(page)
    if _pwd_visible(page):         # 登录后又被踢回登录页
        _abort_page("登录成功但又被送回登录页，请检查该账号是否有此系统的访问权限"
                    f"（当前停留 {_cur_url(page)}）")
    if not _has_content(page):     # 白屏兜底：再导航一次
        page.goto(target, wait_until="domcontentloaded", timeout=60000)
        _wait_landing(page, timeout=20000)

'''
