"""本地登录态验证站点（自检用，不是平台运行时依赖）。

用途：给 UI 自动化的「登录辅助」（`core/ui/login_template.py`）做端到端验证——
真实业务环境（SSO/OAuth）没有账号无法反复试，这里用最小站点复现同样的形态：

    GET  /         未登录 → 登录表单；已登录 → 业务页（含「车辆查询」按钮与两个 tab）
    POST /login    校验 demo/demo123，成功种 cookie 后 302 回 /

跑法：
    .venv\\Scripts\\python.exe scripts/demo_login_site.py 8088
然后用它当 BASE_URL 生成脚本执行，写 TEST_USER=demo TEST_PASS=demo123。
刻意不做「记住我」「验证码」等真实站点才有的东西：这个站点的唯一目的是证明
「落到登录页 → 自动填表 → 提交 → 回到业务页」这条链路真的能跑通。
"""

from __future__ import annotations

import html
import http.cookies
import sys
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

USER, PASSWORD = "demo", "demo123"
COOKIE = "sid"
TOKEN = "ok"

LOGIN_PAGE = """<!DOCTYPE html><html lang="zh"><head><meta charset="utf-8">
<title>登录 - 演示系统</title></head><body>
<h1>演示系统登录</h1>
<form method="post" action="/login">
  <p><input type="text" name="username" placeholder="账号" size="20"></p>
  <p><input type="password" name="password" placeholder="密码" size="20"></p>
  <p><button type="submit">登录</button></p>
  <p class="tip">账号 demo / 密码 demo123</p>
</form></body></html>"""

HOME_PAGE = """<!DOCTYPE html><html lang="zh"><head><meta charset="utf-8">
<title>车辆查询 - 演示系统</title></head><body>
<h1>演示系统</h1>
<nav><button type="button" id="nav-vehicle">车辆查询</button></nav>
<div role="tablist">
  <div role="tab" aria-selected="true">实时位置</div>
  <div role="tab" aria-selected="false">历史轨迹</div>
</div>
<p id="hint">已登录用户：{user}</p>
</body></html>"""


def _logged_in(handler) -> str:
    """返回已登录用户名（未登录返回空串）。"""
    raw = handler.headers.get("Cookie") or ""
    jar = http.cookies.SimpleCookie()
    try:
        jar.load(raw)
    except http.cookies.CookieError:
        return ""
    return USER if jar.get(COOKIE) and jar[COOKIE].value == TOKEN else ""


class Handler(BaseHTTPRequestHandler):
    server_version = "DemoLoginSite/1.0"

    def _send(self, body: str, code: int = 200, headers: dict | None = None) -> None:
        raw = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler 接口
        path = urllib.parse.urlparse(self.path).path
        if path in ("/", "/index.html", "/home"):
            user = _logged_in(self)
            if not user:
                return self._send(LOGIN_PAGE)
            return self._send(HOME_PAGE.format(user=html.escape(user)))
        if path == "/favicon.ico":
            self.send_response(204)
            self.end_headers()
            return None
        return self._send("<h1>404</h1>", 404)

    def do_POST(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler 接口
        if urllib.parse.urlparse(self.path).path != "/login":
            return self._send("<h1>404</h1>", 404)
        length = int(self.headers.get("Content-Length") or 0)
        form = urllib.parse.parse_qs(self.rfile.read(length).decode("utf-8", "ignore"))
        got_user = (form.get("username") or [""])[0].strip()
        got_pass = (form.get("password") or [""])[0]
        if got_user == USER and got_pass == PASSWORD:
            cookie = f"{COOKIE}={TOKEN}; Path=/; HttpOnly"
            return self._send("", 302, {"Location": "/", "Set-Cookie": cookie})
        return self._send(LOGIN_PAGE.replace("演示系统登录", "账号或密码错误"), 200)

    def log_message(self, fmt: str, *args) -> None:  # 安静点，别刷屏
        sys.stderr.write("[demo] " + fmt % args + "\n")


def serve(port: int = 8088) -> None:
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"demo 站点: http://127.0.0.1:{port}/  账号 {USER} / 密码 {PASSWORD}")
    print("Ctrl+C 结束")
    srv.serve_forever()


if __name__ == "__main__":
    serve(int(sys.argv[1]) if len(sys.argv) > 1 else 8088)
