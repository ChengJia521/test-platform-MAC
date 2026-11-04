#!/usr/bin/env python3
"""按平台 Web 页面的同一链路提交用例生成（不是另一套生成入口）。

等价于在 `http://127.0.0.1:8932/cases` 上：填项目名 → 选「完整需求」→ 选「本次变更」
→ 上传并解析 → 勾选受影响章节 → 点「生成测试用例」。**不重写任何生成逻辑**：
需求拼装用平台的 `_build_requirement`（经 /cases/run 触发）、分批用 `case_jobs`、
落库用 `write_cases`，这里只负责发 HTTP 表单和读进度。

    先启动平台：python start.py 8932
    python scripts/run_cases_page.py \\
        --baseline 需求.docx --change 变更.docx \\
        --project <项目名> --section 3.1.1

--section 是「旧文档里被改动的章节号」，用于勾选章节时按前缀匹配（只勾受影响的，
不是全书）；不给就勾全部章节。
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import os
import re
import sys
import time
import urllib.parse
import urllib.request
import uuid

BASE = "http://127.0.0.1:8932"


def _post_multipart(url: str, fields: dict[str, str], files: dict[str, str]) -> str:
    """multipart/form-data 提交（浏览器表单的同款编码）。"""
    boundary = "----" + uuid.uuid4().hex
    body = bytearray()
    for name, val in fields.items():
        body += f"--{boundary}\r\n".encode()
        body += f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode()
        body += f"{val}\r\n".encode()
    for name, path in files.items():
        fn = os.path.basename(path)
        ctype = mimetypes.guess_type(fn)[0] or "application/octet-stream"
        body += f"--{boundary}\r\n".encode()
        body += (f'Content-Disposition: form-data; name="{name}"; '
                 f'filename="{fn}"\r\n').encode()
        body += f"Content-Type: {ctype}\r\n\r\n".encode()
        with open(path, "rb") as f:
            body += f.read()
        body += b"\r\n"
    body += f"--{boundary}--\r\n".encode()
    req = urllib.request.Request(url, data=bytes(body), headers={
        "Content-Type": f"multipart/form-data; boundary={boundary}"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return r.read().decode("utf-8", "replace")


def _post_form(url: str, fields: list[tuple[str, str]]) -> str:
    data = urllib.parse.urlencode(fields).encode()
    req = urllib.request.Request(url, data=data, headers={
        "Content-Type": "application/x-www-form-urlencoded"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return r.read().decode("utf-8", "replace")


def _get(url: str) -> str:
    with urllib.request.urlopen(url, timeout=60) as r:
        return r.read().decode("utf-8", "replace")


def parse_chapters(html: str) -> list[tuple[str, str]]:
    """从 step=2 页面抓章节勾选框：(number, 标题)。

    页面形态（app2.py 渲染）：`<input type="checkbox" name="chapter"
    value="3.1.1.1.1" checked><span><b>3.1.1.1.1</b> 车辆实时位置查询</span>`
    """
    out = []
    for m in re.finditer(
            r'name="chapter"\s+value="([^"]+)"[^>]*>(.*?)</span>', html, re.S):
        num = m.group(1)
        title = re.sub(r"<[^>]+>", " ", m.group(2))
        title = re.sub(r"\s+", " ", title).replace(num, "", 1).strip()
        out.append((num, title))
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="按平台页面链路提交生成")
    ap.add_argument("--baseline", required=True, help="完整需求 / 旧 PRD")
    ap.add_argument("--change", default="", help="本次变更说明")
    ap.add_argument("--project", required=True)
    ap.add_argument("--section", action="append", default=[],
                    help="旧文档里被改动的章节号，可重复；不给=勾全部")
    ap.add_argument("--kind", default="ui")
    ap.add_argument("--extra", default="")
    ap.add_argument("--timeout", type=int, default=2400)
    args = ap.parse_args()

    files = {"baseline_file": args.baseline}
    if args.change:
        files["change_file"] = args.change

    print(f"[page] ① 上传并解析：project={args.project} "
          f"文件={list(files)}", flush=True)
    html = _post_multipart(f"{BASE}/cases/upload",
                           {"project": args.project}, files)
    if "未提供内容" in html or "解析失败" in html:
        print("[page] 上传被拒，页面返回：", html[:400])
        return 2

    step2 = f"{BASE}/cases?" + urllib.parse.urlencode(
        {"step": "2", "project": args.project})
    chs = parse_chapters(_get(step2))
    print(f"[page] ② 解析到 {len(chs)} 个章节", flush=True)
    for num, title in chs[:40]:
        print(f"      {num} {title[:34]}")

    def hit(num: str) -> bool:
        if not args.section:
            return True
        return any(num == s or num.startswith(s + ".") for s in args.section)

    picked = [num for num, _ in chs if hit(num)]
    if not picked:
        print(f"[page] --section {args.section} 一个章节都没匹配上，"
              f"可用：{[n for n, _ in chs][:12]}")
        return 2
    print(f"[page] 勾选 {len(picked)} 个章节：{picked}", flush=True)

    fields = [("project", args.project), ("kind", args.kind),
              ("extra", args.extra)]
    fields += [("chapter", n) for n in picked]
    print("[page] ③ 提交生成（/cases/run）", flush=True)
    run_html = _post_form(f"{BASE}/cases/run", fields)

    m = re.search(r'var jid = "([^"]+)"', run_html)
    if not m:
        print("[page] 提交后没拿到 job id，页面返回：", run_html[:400])
        return 2
    jid = m.group(1)
    print(f"[page] ④ 轮询进度 job={jid}（关掉本脚本不会中断后台生成）", flush=True)
    job_url = f"{BASE}/cases/job?jid={urllib.parse.quote(jid)}"
    seen = 0
    t0 = time.time()
    while time.time() - t0 < args.timeout:
        try:
            data = json.loads(_get(job_url))
        except Exception:                       # noqa: BLE001
            data = {}
        steps = data.get("steps") or []
        for s in steps[seen:]:
            print("  " + str(s)[:220], flush=True)
        seen = len(steps)
        if data.get("status") in ("done", "error"):
            print(f"[page] 完成：status={data.get('status')} "
                  f"count={data.get('count')} file={data.get('draft_file')} "
                  f"用时 {time.time() - t0:.0f}s")
            return 0 if data.get("status") == "done" else 1
        time.sleep(2)
    print(f"[page] 等待超时（{args.timeout}s）")
    return 3


if __name__ == "__main__":
    raise SystemExit(main())
