# -*- coding: utf-8 -*-
"""web.app2 拆分模块：UI 自动化：执行、环境与收集（原 web/app2.py）。"""
from __future__ import annotations

import html
import json
import os
import re
import shutil
import time
import sys
import urllib.parse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import core.runs as runs  # noqa: E402
import core.store as store  # noqa: E402
from core import kb_store  # noqa: E402
from core.generator.case_generator import build_prompt, generate  # noqa: E402
from core.generator.feedback_store import (  # noqa: E402
    feedback_rules, relevant_feedback, add_feedback, add_edit,
)
from core.generator.glossary import load_glossary  # noqa: E402
from core.ui.script_generator import generate as gen_ui_script, is_automatable  # noqa: E402
from core.ui import selectors as ui_selectors  # noqa: E402
# 环境侦察的页面层单独一块（app2 已经很长）：卡片 + POST 结果页。
# 它反过来要用 app2 的 page/esc 时才延迟 import，所以这里模块级 import 不成环。
import web.case_env_views as case_env_views  # noqa: E402
import web.recon_views as recon_views  # noqa: E402

# 用例生成已交给 Agent：标准 10 列与样式在 spec，任务进度在 case_jobs。
from core.agents.case_agent import spec  # noqa: E402
from core.agents.case_agent.sheets import EXTRA_SHEETS  # noqa: E402 附加 sheet 跳过用
import web.case_jobs as case_jobs  # noqa: E402
# 追问闭环（2026-11-04）：台账（未闭环问题唯一权威存储）+ 追问文档读写。
import web.question_store as question_store  # noqa: E402
import web.questions_doc as questions_doc  # noqa: E402
# 需求对齐（生成前置确认，2026-11-05）：提纲/编辑页与注入都在 web/align_views。
import web.align_views as align_views  # noqa: E402
# 缺陷转回归（bugs/ 单据 → R- 用例，2026-11-05）：生成与并入都在 web/bug_views。
import web.bug_views as bug_views  # noqa: E402
# UI 执行的异步化：pytest 放后台线程 + 子进程跑，页面轮询真实进度。
import web.exec_jobs as exec_jobs  # noqa: E402
# 静态外观（赛博风 CSS）单独放 assets：视图函数改起来不用在 4000 行里翻样式。
from web.assets import CSS  # noqa: E402




def __getattr__(name):
    """未在本模块定义的全局名（含被测试 monkeypatch 的函数/常量）动态取 web.app2。"""
    from web import app2 as _a
    try:
        return getattr(_a, name)
    except AttributeError:
        raise AttributeError(name) from None



def _mp(_name, *a, **k):
    """经 web.app2 动态调用（测试会 monkeypatch 的入口）。"""
    from web import app2 as _a
    return getattr(_a, _name)(*a, **k)

__all__ = ['_guard_script', '_decode_out', '_bypass_proxy', '_has_stray_conftest', '_shot_dir_of', '_pytest_args', 'save_collect', 'load_collect', '_expand_note', '_collect_for_run', '_shot_index']

def _guard_script(script: str) -> str | None:
    """Reject anything pytest would execute outside the archive. Empty = ok.

    The path arrives in a hidden form field, so a tampered value would
    otherwise mean executing an arbitrary file. 平台自己的脚本有两处：
    Agent 归档的 scripts/ 与「一次执行」归档的 runs/<时间戳>/
    """
    if not script or not os.path.exists(script):
        return "脚本文件不存在"
    real = os.path.realpath(script)
    base = os.path.realpath(store.PROJECTS_DIR) + os.sep
    norm = script.replace(os.sep, "/")
    if not (real.startswith(base) and ("/scripts/" in norm or "/runs/" in norm)):
        return "脚本不在平台归档目录内，拒绝执行"
    return None


def _decode_out(stdout: bytes | None, stderr: bytes | None) -> str:
    """子进程输出解码：中文 Windows 上 pytest 按 GBK 写管道，父进程若按 UTF-8 解
    会在 subprocess 的读线程里抛 UnicodeDecodeError —— 线程直接死掉，stdout 变回
    None，再去做 `stdout + stderr` 就报「unsupported operand: NoneType + str」，
    明明是「跑完了」却被记成「启动失败」。这里按 utf-8 → gbk 逐级尝试，都不行
    再 replace 兜底，保证永远拿到字符串、中文日志也不糊。
    """
    raw = (stdout or b"") + (stderr or b"")
    if not raw:
        return ""
    for enc in ("utf-8", "gbk"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace")


def _bypass_proxy(env: dict, url: str) -> None:
    """把被测地址加进 NO_PROXY。

    本机常年挂着 HTTP_PROXY（开发机的公司代理），被测站点是内网 IP 时，
    子进程里的 requests 会把请求打到代理上、拿到 502/超时——现象是「接口用例
    全红」或「页面打不开」，跟用例本身无关。localhost 已由 start.py 处理，
    但被测地址天天换，只能在真正执行时按 BASE_URL 现算。
    """
    if not url:
        return
    parts = urllib.parse.urlsplit(url)
    host = parts.hostname or ""
    if not host:
        return
    adds = [host, host + ":" + str(parts.port)] if parts.port else [host]
    adds += ["localhost", "127.0.0.1"]
    cur = (env.get("NO_PROXY") or env.get("no_proxy") or "")
    items = [p.strip() for p in cur.split(",") if p.strip()]
    for add in adds:
        if add not in items:
            items.append(add)
    env["NO_PROXY"] = env["no_proxy"] = ",".join(items)


def _has_stray_conftest(script: str) -> bool:
    """脚本目录链上（平台根之外）是否藏着 conftest.py。

    `--confcutdir=<平台根>` 只保证不再向上越过平台根，但从脚本所在目录一路到
    平台根之间的 conftest.py 仍会被加载——归档目录里被放一个就等于被执行。
    这里先探一遍，发现就整轮关掉 conftest，宁可少一个钩子也不执行陌生代码。
    """
    root = os.path.realpath(store.ROOT)
    d = os.path.dirname(os.path.realpath(script))
    while True:
        if os.path.realpath(d) != root:
            if os.path.isfile(os.path.join(d, "conftest.py")):
                return True
        parent = os.path.dirname(d)
        if parent == d or os.path.realpath(d) == root:
            return False
        d = parent


def _shot_dir_of(results: str) -> str:
    """截图目录 = allure-results 的兄弟目录 artifacts（<run>/report/artifacts）。"""
    return os.path.join(os.path.dirname(os.path.abspath(results)), "artifacts")


def _pytest_args(py: str, script: str, results: str, env: dict,
                 collect_only: bool = False) -> list[str]:
    """pytest 命令行：同步执行与后台执行共用，避免两处参数漂移。

    conftest 加载：用 `--confcutdir=<平台根>` 只加载平台根那一个 conftest.py
    （失败截图钩子在里面）。脚本目录链上若另有 conftest.py，降级为
    `--noconftest`——归档目录里的 conftest 等于任意代码执行，不能赌。

    截图：真正执行时加 `--screenshot=only-on-failure --output=<artifacts>`。
    `--output` 统一用正斜杠：反斜杠在 PYTEST_ADDOPTS 场景下会被当转义吃掉，
    截图静默丢失（实测中文目录本身没问题，问题在反斜杠与空格分割）。

    collect_only=True 时只收集不执行，用来算用例总数——不加 --alluredir，
    否则会在真正的执行之前先造出一个空的结果目录。
    """
    # pytest 8.x 下脚本若不在 ROOT 内，--confcutdir=ROOT 会向上扫到根目录并
    # 误收集无关包（实测触发 /var/agentx PermissionError）。只有脚本位于平台内
    # 才加载根 conftest；平台外脚本整轮 --noconftest + 以脚本目录为 rootdir。
    real_root = os.path.realpath(store.ROOT)
    real_script = os.path.realpath(script)
    try:
        inside = os.path.commonpath([real_script, real_root]) == real_root
    except ValueError:
        inside = False
    if inside and not _has_stray_conftest(script):
        root_arg = os.path.abspath(store.ROOT).replace(os.sep, "/")
        conf, rootdir = f"--confcutdir={root_arg}", root_arg
    else:
        conf = "--noconftest"
        rootdir = os.path.dirname(os.path.abspath(script)).replace(os.sep, "/")
    args = [py, "-m", "pytest", script, "--no-header", conf,
            f"--rootdir={rootdir}"]
    # -v 只在真正执行时加：收集时 -v 会把 -q 抵掉，输出变成 `<Dir>/<Function ...>`
    # 的树形文本，解析节点 id 得靠正则猜；只留 -q 时是一行一个节点 id
    # （script.py::test_x[chromium-文件.xlsx]），「用例数」才数得准。
    if not collect_only:
        args.append("-v")
    # 页面下拉框把 BROWSER 传进环境里，但 pytest-playwright 只认 --browser
    # 命令行参数，且只接受 chromium/firefox/webkit——其它值统一回退 chromium，
    # 否则一次误选就会让整轮执行以「参数非法」失败。
    if _mp("_has_module", py, "pytest_playwright"):
        browser = (env.get("BROWSER") or "chromium").strip().lower()
        args.append(f"--browser={browser if browser in _BROWSERS else 'chromium'}")
    if collect_only:
        args += ["--collect-only", "-q", "-p", "no:cacheprovider"]
    else:
        # 截图目录必须先建好：pytest-playwright 不会自己 mkdir --output 的父链，
        # 目录不存在时只在日志里嘀咕一句、png 一张都不落。
        shot = _shot_dir_of(results)
        try:
            os.makedirs(shot, exist_ok=True)
        except Exception:  # noqa: BLE001  建不出来就让 --screenshot 空转，不阻断执行
            shot = ""
        if _mp("_has_module", py, "pytest_playwright"):
            args.append("--screenshot=only-on-failure")
            if shot:
                args.append(f"--output={shot.replace(os.sep, '/')}")
        if _mp("_has_allure", py):
            args.append(f"--alluredir={results}")
        else:
            args += ["-p", "no:cacheprovider"]
    return args


def save_collect(run_dir: str, counts: dict) -> None:
    """把收集结果落到 runs/<时间戳>/collect.json，后续页面直接读，不重复收集。"""
    try:
        with open(os.path.join(run_dir, COLLECT_NAME), "w", encoding="utf-8") as f:
            json.dump(counts, f)
    except OSError:
        pass          # 落盘失败不影响生成，只是每次都要重新收集


def load_collect(run_dir: str) -> dict:
    """读回收集结果；没有（旧归档 / 落盘失败）返回空 dict。"""
    try:
        with open(os.path.join(run_dir, COLLECT_NAME), encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _expand_note(base: int, total: int) -> str:
    """参数化展开的拆分说明：`98 条用例 + 5 条数据文件展开`。

    没有展开（或数字缺失 / 对不上）时返回空串，页面据此**不显示**这一行——
    宁可少一行，也不要显示「103 条用例 + -5 条展开」这种一眼就错的东西。
    """
    try:
        base, total = int(base or 0), int(total or 0)
    except (TypeError, ValueError):
        return ""
    if base <= 0 or total <= base:
        return ""
    return f"{base} 条用例 + {total - base} 条数据文件展开"


def _collect_for_run(run: dict, script_path: str, url: str, user: str,
                     pwd: str) -> dict:
    """脚本生成后立刻收集一次，拿「实际会跑多少条测试实例」。

    为什么要专门收集：批量上传用例带 `@pytest.mark.parametrize("batch_file", ...)`，
    一条用例按数据文件展开成 N 个实例。执行页按用例数说「共 98 条可执行」，
    进度页按实例数说「/103」，用户第一反应是「少跑了 5 条」。
    脚本刚写完内存里没有这个数，只能问 pytest 要（收集不执行、不开浏览器，几秒）。

    收集失败（解释器没装 pytest / 脚本语法坏到收集不了）返回两个 0，
    页面不显示展开行，也不挡着生成——生成本身已经过了 ast.parse。
    """
    env = _mp("_pytest_env", {"BASE_URL": url, "TEST_USER": user, "TEST_PASS": pwd})
    results = os.path.join(run["dir"], runs.REPORT_SUBDIR, "allure-results")
    try:
        counts = exec_jobs.collect_counts(script_path, results, env)
    except Exception:  # noqa: BLE001
        return {"total": 0, "base": 0}
    if counts.get("total", 0) > 0:
        save_collect(run["dir"], counts)
    return counts


def _shot_index(rdir: str, loaded: list[dict]) -> tuple[dict, dict]:
    """把失败截图整理成 `{用例节点: [相对路径]}` 与 `{用例节点: 详情}`。

    rdir 是 `<run>/report`（allure 结果与 artifacts 都在它下面）；返回的相对路径
    一律以 run 目录为基准（`report/artifacts/ui/x.png`），页面拿它拼 /shot?f=。

    首选 conftest.py 写的 `artifacts/ui/shots.jsonl`——由产生截图的一侧直接记下
    pytest nodeid，比在收尾端拿 allure 的 fullName 反推可靠（参数化后两者不逐字
    相等）。清单不存在时（旧 run，或 conftest 被 --noconftest 关掉）退化为扫
    目录，按 `test-NN` 编号与用例名对齐，至少不丢已落盘的 png。
    """
    art = os.path.join(rdir, "artifacts")
    base_dir = os.path.dirname(rdir)              # run 目录，相对路径的基准
    ui_dir = os.path.join(art, "ui")
    shots: dict[str, list[str]] = {}
    details: dict[str, dict] = {}

    # ① 索引清单（准确路径 + 失败时 URL）
    idx = os.path.join(ui_dir, SHOT_INDEX_NAME)
    if os.path.isfile(idx):
        try:
            for line in open(idx, encoding="utf-8", errors="replace"):
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except Exception:
                    continue
                node = rec.get("node") or rec.get("name") or ""
                if not node:
                    continue
                fname = rec.get("shot") or ""
                full = os.path.join(ui_dir, fname) if fname else ""
                rel = (os.path.relpath(full, base_dir).replace(os.sep, "/")
                       if full and os.path.isfile(full) else "")
                if rel:
                    shots.setdefault(node, []).append(rel)
                details[node] = {"url": rec.get("url", ""), "status": rec.get("status", ""),
                                 "shot": rel, "phase": rec.get("phase", "")}
        except Exception:  # noqa: BLE001  清单坏了就当没有，别让收尾整个失败
            pass

    # ② 兜底：pytest-playwright 的 --output/<slug>/test-failed-*.png
    #    slug 里带 test-09-...，拿编号去对用例名（test_09_...）；ui/ 已在 ① 处理过。
    if os.path.isdir(art):
        for root, _dirs, files in os.walk(art):
            if os.path.realpath(root) == os.path.realpath(ui_dir):
                continue
            for fn in files:
                if not fn.lower().endswith(".png"):
                    continue
                full = os.path.join(root, fn)
                rel = os.path.relpath(full, base_dir).replace(os.sep, "/")
                m = re.search(r"test-(\d+)", rel)
                if not m:
                    continue
                num = m.group(1)
                target = next((n for n in details
                               if re.search(rf"test_{num}(?:_|\[|$)", n)), "")
                if not target:
                    for r in loaded:
                        nm = str(r.get("name", ""))
                        if re.match(rf"test_{num}_", nm):
                            target = (r.get("fullName") or nm).strip()
                            break
                if not target or shots.get(target):
                    # 已有 conftest 那张（带 URL、短名可控）就别再挂 playwright 的
                    # 同内容副本：一个用例两行图只会让结果页变长，信息量没增加。
                    continue
                shots.setdefault(target, []).append(rel)
                details.setdefault(target, {"url": "", "status": "", "shot": rel,
                                            "phase": ""})

    # ③ 用 allure 的最终 status 覆盖 conftest 的猜测：conftest 在 call 阶段只能
    # 记 failed，而 allure-pytest 会把 Playwright 的 TimeoutError 判成 broken。
    # 「断言不过」和「执行炸了」必须分开，否则又回到"91 条显示成 5 条"的老问题。
    by_name = {str(r.get("name", "")): r for r in loaded if r.get("name")}
    for node, info in details.items():
        hit = by_name.get(node.rsplit("::", 1)[-1])
        if hit is not None:
            info["status"] = hit.get("status", info["status"])
    return shots, details
