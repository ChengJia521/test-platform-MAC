"""平台根 conftest：UI 自动化失败时的截图与现场信息采集。

加载方式（见 web/app2.py `_pytest_args`）：`--confcutdir=<平台根>`，只让 pytest
从脚本目录向上找到这里为止；归档目录里如果被放了 conftest.py，`_pytest_args`
会检测到并降级为 `--noconftest`。

为什么不用 pytest-playwright 的 `--screenshot` 单独兜底：那个只把 png 写到
`--output/<slug>/` 下、不挂进 allure，而且 broken（setup 阶段失败）拿不到用例行。
这里自己截图，既能保证文件名可预测，也能把「失败那一刻的 URL」一起挂上去。

约束：
- 只在 failed / broken 截，passed 一律不截（省磁盘与时长）；
- 文件名 ASCII 安全（nodeid 含中文与 emoji，必须剥掉）；
- 任何异常都吞掉：截图失败绝不能把一次已经在失败的执行再搞崩。
"""

import hashlib
import json
import os
import re

import pytest

SHOT_SUBDIR = "ui"          # <artifacts>/ui/<短名>.png
SHOT_INDEX = "shots.jsonl"  # <artifacts>/ui/shots.jsonl：用例节点 → 截图，给收尾端读


def _shot_root(config) -> str:
    """截图根目录：优先 pytest-playwright 的 --output，退到环境变量。"""
    try:
        out = config.getoption("output")
    except Exception:                       # 插件没装 / 选项名变了
        out = ""
    if not out:
        out = os.environ.get("UI_SHOT_DIR", "")
    return str(out or "")


def _short_key(nodeid: str) -> str:
    """用例节点 → ASCII 安全短名（test_09-1a2b3c）。

    只取 `test_<数字>` 前缀：用例名里带中文、emoji（如 `点击🔍`）和参数化后缀
    （`[chromium-批量.xlsx]`），整段清洗后要么超长、要么把参数也带进来。
    同名前缀靠 nodeid 的短哈希区分，避免参数化时后一张覆盖前一张。
    """
    tail = nodeid.rsplit("::", 1)[-1]
    m = re.match(r"(test_\d+)", tail)
    base = m.group(1) if m else re.sub(r"[^A-Za-z0-9_]", "", tail)[:24] or "case"
    digest = hashlib.md5(nodeid.encode("utf-8")).hexdigest()[:6]
    return f"{base}-{digest}"


def _live_page(item):
    """取该用例的 page，并确认它还没关。取不到返回 None。"""
    page = (getattr(item, "funcargs", None) or {}).get("page")
    if page is None:
        return None
    try:
        if page.is_closed():
            return None
    except Exception:                       # 对象已 GC / 事件循环已停
        return None
    return page


def _attach(allure_mod, body, name, kind):
    try:
        allure_mod.attach(str(body)[:4000], name=name, attachment_type=kind)
    except Exception:
        pass


def _append_index(folder: str, rec: dict) -> None:
    """追加一行 JSONL 索引。

    收尾端（web/app2._finalize_run）拿到的是 allure 结果，里面的 `fullName`
    与 pytest 的 `nodeid` 不保证逐字一致（参数化、相对路径都会变），靠字符串
    匹配等于给自己埋坑。这里由产生截图的一侧直接写下 nodeid，读到就是准的。
    """
    try:
        with open(os.path.join(folder, SHOT_INDEX), "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:
        pass


@pytest.hookimpl(tryfirst=True, hookwrapper=True)
def pytest_runtest_makereport(item, call):
    """失败/异常时：截一张图 + 记录当前 URL，两者都挂到该用例的 allure。"""
    outcome = yield
    report = outcome.get_result()
    if report.when not in ("setup", "call"):
        return
    if not report.failed:
        return

    root = _shot_root(item.config)
    page = _live_page(item)

    # URL 先记：截图失败也要留下「当时停在哪」，这是定位跳转类问题最省事的信息。
    url = ""
    if page is not None:
        try:
            url = page.url
        except Exception:
            url = ""
    try:
        import allure as _allure           # 平台执行端必然装了 allure-pytest
    except Exception:
        _allure = None

    if url:
        report.sections.append(("失败时页面 URL", url))
        if _allure is not None:
            _attach(_allure, url, "失败时页面 URL",
                    getattr(_allure.attachment_type, "TEXT", None))

    # 每个失败/异常都留一条索引（哪怕没截成图）：结果页要能区分
    # 「截了但没截到」和「这条根本没进页面」（setup 就挂了）。
    rec = {"node": item.nodeid, "name": item.name,
           "status": "failed" if report.when == "call" else "broken",
           "url": url, "shot": "", "phase": report.when}

    if root and page is not None:
        try:
            import allure as _allure
        except Exception:
            _allure = None
        folder = os.path.join(root, SHOT_SUBDIR)
        try:
            os.makedirs(folder, exist_ok=True)
        except Exception:
            folder = ""
        if folder:
            path = os.path.join(folder, f"{_short_key(item.nodeid)}.png")
            try:
                # full_page=False：真实故障常在首屏内，全页截图对长表格会拉成几千像素、
                # 缩略图完全看不清。需要整页可在报告里人工补。
                page.screenshot(path=path, full_page=False, timeout=8000)
            except Exception:
                path = ""
            if path and os.path.isfile(path):
                rec["shot"] = os.path.basename(path)
                report.sections.append(("失败截图", path))
                if _allure is not None:
                    try:
                        _allure.attach.file(path, name="失败截图",
                                            attachment_type=_allure.attachment_type.PNG)
                    except Exception:
                        pass
            _append_index(folder, rec)
    elif root:
        folder = os.path.join(root, SHOT_SUBDIR)
        if os.path.isdir(folder):
            _append_index(folder, rec)
