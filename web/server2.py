#!/usr/bin/env python3
"""HTTP entry point: 6-section test platform."""

import json
import os
import sys
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import web.app2 as app  # noqa: E402
import web.case_jobs as case_jobs  # noqa: E402
import web.formparse as formparse  # noqa: E402
import web.case_env_views as case_env_views, web.forensics_views as forensics_views  # noqa: E402
import web.recon_views as recon_views  # noqa: E402
import web.align_views as align_views  # noqa: E402
import web.review_views as review_views  # noqa: E402
import web.txx_views as txx_views  # noqa: E402
import web.runs_views as runs_views  # noqa: E402
import core.store as store  # noqa: E402
import web.agent_jobs as agent_jobs  # noqa: E402


def _mime_for(filename: str) -> str:
    """Content type by extension, so each download opens in the right app."""
    ext = os.path.splitext(filename)[1].lower()
    return {
        ".xlsx": "application/vnd.openxmlformats-officedocument."
                 "spreadsheetml.sheet",
        ".docx": "application/vnd.openxmlformats-officedocument."
                 "wordprocessingml.document",
        ".md": "text/markdown; charset=utf-8",
        ".html": "text/html; charset=utf-8",
        ".pdf": "application/pdf",
        ".py": "text/x-python; charset=utf-8",
        ".json": "application/json; charset=utf-8",
        ".txt": "text/plain; charset=utf-8",
        ".js": "text/javascript; charset=utf-8",
    }.get(ext, "application/octet-stream")


class Handler(BaseHTTPRequestHandler):
    def _send(self, body, ctype="text/html; charset=utf-8", extra=None):
        # 视图返回 {"_redirect": url} 表示「别渲染页面，让浏览器跳过去」（导出追问
        # 文档这类先落盘再给下载链的流程）。收在这里统一处理：GET 与 POST 两条分发
        # 都走它，任一侧漏判都会把 dict 当字符串发出去（len(dict)==1 → 空响应，
        # 实测「导出追问文档」按钮点了没反应）。
        if isinstance(body, dict) and body.get("_redirect"):
            self.send_response(302)
            self.send_header("Location", str(body["_redirect"]))
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        raw = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(raw)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        q = urllib.parse.parse_qs(u.query, encoding='utf-8')

        # UI 自动化暂停：/ui 与它的所有子端点一律落到提示页（后端链路仍在，开关见 app2）
        if app.UI_AUTOMATION_PAUSED and u.path.startswith("/ui"):
            self._send(app.view_ui_paused())
            return

        # Agent 统一入口（第 ④ 环）：4 个端点与具体 Agent 数量无关，新增 Agent
        # 只改 config/agents.json，不在这里加路由。旧页面端点一字不动。
        if u.path == "/agent/list":
            self._send(json.dumps(agent_jobs.list_agents(), ensure_ascii=False),
                       "application/json; charset=utf-8")
            return
        if u.path in ("/agent/progress", "/agent/result"):
            jid = q.get("jid", [""])[0]
            res = (agent_jobs.progress(jid) if u.path == "/agent/progress"
                   else agent_jobs.result(jid))
            self._send(json.dumps(res, ensure_ascii=False),
                       "application/json; charset=utf-8")
            return

        if u.path == "/download":
            name = urllib.parse.unquote(q.get("f", [""])[0])
            path = name if os.path.isabs(name) else os.path.join(ROOT, name)
            # 只允许下载平台自己产出的目录。否则 /download?f=/etc/passwd 或
            # f=<项目>/.env 会把 API Key 和系统文件发出去。
            # realpath 对 %00 空字节会抛 ValueError，必须显式拦截（实测 500 断连）。
            if "\x00" in path:
                self.send_error(400)
                return
            real = os.path.realpath(path)
            allowed = [os.path.realpath(d) for d in (
                os.path.join(ROOT, "data"), store.PROJECTS_DIR,
                store.REPORTS_DIR, store.DATA)]
            if not any(real == d or real.startswith(d + os.sep) for d in allowed):
                self.send_error(403)
                return
            if not os.path.exists(real):
                self.send_error(404)
                return
            data = open(real, "rb").read()
            fn = os.path.basename(real)
            # Content type must follow the real extension: a hardcoded xlsx MIME
            # made .docx/.md downloads unusable.
            mime = _mime_for(fn)
            self._send(data, mime,
                       {"Content-Disposition": f"attachment; filename*=UTF-8''"
                                               f"{urllib.parse.quote(fn)}"})
            return

        # 失败截图内联展示：与 /download 同一套白名单，但用 inline 且只放图片。
        # 走 /download 会把 png 变成附件下载，结果页的 <img> 直接裂图。
        if u.path == "/shot":
            name = urllib.parse.unquote(q.get("f", [""])[0])
            if not name or "\x00" in name:
                self.send_error(400)
                return
            path = name if os.path.isabs(name) else os.path.join(ROOT, name)
            try:
                real = os.path.realpath(path)
            except (OSError, ValueError):
                self.send_error(400)
                return
            allowed = [os.path.realpath(d) for d in (store.PROJECTS_DIR,
                                                     store.REPORTS_DIR)]
            if not any(real == d or real.startswith(d + os.sep) for d in allowed):
                self.send_error(403)
                return
            ext = os.path.splitext(real)[1].lower()
            if ext not in (".png", ".jpg", ".jpeg", ".webp"):
                self.send_error(403)
                return
            if not os.path.isfile(real):
                self.send_error(404)
                return
            data = open(real, "rb").read()
            self._send(data, {".png": "image/png", ".jpg": "image/jpeg",
                              ".jpeg": "image/jpeg",
                              ".webp": "image/webp"}[ext],
                       {"Cache-Control": "private, max-age=600"})
            return

        # 生成 / 补充生成批次进度：只回 JSON，供进度页每 2 秒 fetch（不渲染页面）。
        if u.path in ("/cases/job", "/cases/regen/job"):
            res = (case_jobs.progress(q.get("jid", [""])[0])
                   if u.path == "/cases/job" else app.view_cases_regen_job(q))
            self._send(json.dumps(res, ensure_ascii=False),
                       "application/json; charset=utf-8")
            return

        # UI 执行的实时进度（数 allure-results 里的结果文件）：
        # 与 /cases/job 一样只回 JSON，供进度页每 2 秒轮询。
        if u.path == "/ui/progress":
            self._send(json.dumps(app.view_ui_progress(q), ensure_ascii=False),
                       "application/json; charset=utf-8")
            return

        # 停止执行：杀 pytest 进程树，后台线程收尾出「已跑完部分」的报告。
        if u.path == "/ui/stop":
            self._send(json.dumps(app.view_ui_stop(q), ensure_ascii=False),
                       "application/json; charset=utf-8")
            return

        # Web 测试 Agent 的进度轮询：与 /cases/job 同一套 job，只是 payload 不同。
        if u.path == "/ui/agent/progress":
            self._send(json.dumps(app.view_ui_agent_progress(q), ensure_ascii=False),
                       "application/json; charset=utf-8")
            return

        # 本地静态资源（报告工具依赖的 SheetJS 等）：只允许 web/static 下的文件，
        # 并拦截目录穿越，避免 /static/../xxx 读到平台外文件。
        if u.path.startswith("/static/"):
            rel = u.path[len("/static/"):]
            if "/.." in rel or rel.startswith("..") or rel.startswith("/"):
                self.send_error(403)
                return
            fpath = os.path.realpath(
                os.path.join(ROOT, "web", "static", rel))
            allowed = os.path.realpath(
                os.path.join(ROOT, "web", "static"))
            if not fpath.startswith(allowed + os.sep) or not os.path.exists(fpath):
                self.send_error(404)
                return
            self._send(open(fpath, "rb").read(), _mime_for(fpath))
            return

        routes = {
            "/": app.view_home,
            "/cases": app.view_cases,
            "/library": app.view_library,  # 用例库：只读已生成用例文件
            "/cases/result": app.view_cases_result,
            # 补充用例审核区（打回后自动补生成的结果在这里确认并入）
            "/cases/regen": app.view_cases_regen,
            "/cases/questions/export": app.view_questions_export,  # 追问闭环
            "/cases/questions/import": app.view_questions_import,  # 答复导入表单
            "/cases/txx": txx_views.view_txx_close,  # T-xx 答复文本补用例
            "/cases/align": align_views.view_align,  # 需求对齐（生成前确认）
            "/cases/review": review_views.view_review,  # 测试点人工评审+追溯自检
            "/cases/bugs": app.bug_views.view_bugs,  # 缺陷转回归
            "/ui": app.view_ui,
            "/ui/exec": app.view_ui_exec,
            # 执行进度页（POST 提交后立刻跳这里，跑完自动跳 /ui/result）
            "/ui/progress/view": app.view_ui_progress_page,
            # 执行结果页（凭 run_id 取结论；内存 job 丢了就读 result.json）
            "/ui/result": app.view_ui_result,
            # Web 测试 Agent 入口（失败页「让 Agent 诊断/修复」跳这里）
            "/ui/agent": app.view_ui_agent,
            # Agent 任务的结果页（进度页轮询结束后自动跳这里，凭 jid 取结论）
            "/ui/agent/result": app.view_ui_agent_result,
            "/api": app.view_api,
            "/perf": app.view_perf,
            # 按项目回看历史运行（一次执行一个 runs/<时间戳>/ 目录）
            "/runs": runs_views.view_runs,
            "/runs/view": runs_views.view_runs_detail,
            "/report": app.view_report,
            "/report/view": app.view_report_view,
            # /report/frame 是给 iframe 用的裸内容页（不带平台外壳）
            "/report/frame": app.view_report_frame,
            "/settings": app.view_settings, "/forensics": forensics_views.view_forensics,
        }
        fn = routes.get(u.path)
        if fn is None:
            self.send_error(404)
            return
        self._send(fn(q))

    def do_POST(self):
        u = urllib.parse.urlparse(self.path)
        if app.UI_AUTOMATION_PAUSED and u.path.startswith("/ui"):
            self._send(app.view_ui_paused())
            return
        ctype = self.headers.get("Content-Type", "")
        # 统一启动端点收 JSON（params 可以是嵌套结构），旧页面仍走表单解析。
        if self.path == "/agent/start" and ctype.startswith("application/json"):
            length = int(self.headers.get("Content-Length", 0))
            try:
                payload = json.loads(self.rfile.read(length).decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                payload = {}
            res = agent_jobs.start(str(payload.get("graph_id") or ""),
                                   payload.get("params") or {})
            self._send(json.dumps(res, ensure_ascii=False),
                       "application/json; charset=utf-8")
            return
        if ctype.startswith("multipart/form-data"):
            # 原实现用 cgi.FieldStorage，但 cgi 模块已在 Python 3.13 移除
            # （PEP 594）。功能等价的最小替代实现见 web/formparse.py。
            f = formparse.parse_multipart(self.rfile, self.headers)
        else:
            length = int(self.headers.get("Content-Length", 0))
            flat = urllib.parse.parse_qs(
                self.rfile.read(length).decode("utf-8"), keep_blank_values=True,
                encoding="utf-8")
            flat_first = {k: v[0] for k, v in flat.items()}

            class F:
                def getfirst(self, k, d=None):
                    return flat_first.get(k, d)

                def get(self, k, d=None):
                    return flat_first.get(k, d)

                def __contains__(self, k):
                    return k in flat_first

                def __getitem__(self, k):
                    return flat_first[k]

                def getlist(self, k):
                    """All values for a repeated field (e.g. several chapters)."""
                    return flat.get(k, [])
            f = F()

        posts = {
            "/cases/upload": app.view_cases_upload,
            "/cases/prd-del": app.view_cases_prd_del,
            "/cases/run": app.view_cases_run,
            "/cases/save": app.view_cases_save,
            "/cases/regen/save": app.view_cases_regen_save,
            # 追问答复导入（POST）：闭环台账 → 已答口径起补充生成任务
            "/cases/questions/import": app.view_questions_import_save,
            "/cases/txx": txx_views.view_txx_close_save,
            "/cases/align": align_views.view_align_post,
            "/cases/review": review_views.view_review_post,
            "/cases/bugs/merge": app.bug_views.view_bugs_merge,
            # 用例生成页的环境快照（可选增强）：与 /ui/recon 同一套底层，
            # 同步跑、失败立刻给原因——平台必须能在网页上自给自足，不靠外部代跑。
            "/cases/env": case_env_views.view_cases_env, "/forensics/record": forensics_views.record_forensics,
            "/ui/extract": app.view_ui_extract,
            "/ui/run": app.view_ui_run,
            # 环境侦察：同步跑（登录一次 + 每页截图/采元素），跑完直接出结果页。
            # 不放到后台 job：侦察通常十几秒，且失败要立刻看到原因（尤其是被限流）。
            "/ui/recon": recon_views.view_ui_recon,
            # 补侦察：只针对未命中清单里勾选的词，复用已登录页面做局部尝试。
            "/ui/recon/fill": recon_views.view_ui_fill,
            "/ui/exec": app.view_ui_exec_post,
            "/ui/agent": app.view_ui_agent_post,
            "/api/run": app.view_api_run,
            "/api/save": app.view_api_save,
            "/api/exec": app.view_api_exec,
            # 旧 5 章节报告生成后端（load/autofill/build）已移除，
            # 2026-10-22 起改由纯前端工具 web/report_tool.html 承担。
        }
        fn = posts.get(self.path)
        if fn is None:
            self.send_error(404)
            return
        try:
            result = fn(f)
            # 重定向约定收在 _send 里（见其注释），这里不用再判。
            # /report/load 等返回 JSON，供页面局部更新（不刷新整页）。
            # view 可以返回 dict 或已 dumps 的字符串：_send 不认 dict，
            # 这里统一兜一层，否则 len(dict) 会被当成字节数写出截断内容。
            if self.path in ("/report/load", "/report/autofill", "/cases/prd-del"):
                if not isinstance(result, str):
                    result = json.dumps(result, ensure_ascii=False)
                self._send(result, "application/json; charset=utf-8")
            else:
                self._send(result)
        except Exception as e:  # noqa: BLE001 评审页渲染失败回退错误页
            import traceback
            traceback.print_exc()
            self._send(f"<pre>error: {e}</pre>")

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8932
    print(f"test platform: http://127.0.0.1:{port}/")
    # ThreadingHTTPServer: 长耗时请求（跑 pytest 最长 60 分钟）不再占住整个
    # 服务，等待期间仍可翻看其它页面。
    #
    # 平台是单人本地使用，写路径（save_run / add_feedback / usage log）全是
    # 「读 JSON → 改 → 整体覆写」，并发 POST 会丢数据。单人使用不会同时提交
    # 两个写请求，因此这里不引入写锁——真正要并发写时必须先加锁。
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.daemon_threads = True
    # 默认 backlog=5，浏览器一次加载十几张图片/CSS 就会瞬时溢出而被 reset。
    server.request_queue_size = 64
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.shutdown()
