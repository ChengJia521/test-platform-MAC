"""web_agent 的确定性规范层：用例读取、执行计划、脚本风险扫描、修复边界、失败定性。

这里的函数全部是纯函数（无网络、无副作用、可单测）：
- 能代码判断的规则不交给模型自由发挥（计划字段、修复红线、失败分类）；
- tools.py 只做入参解析与转调，graph.py 只做编排。

失败定性三分法（与 System Prompt 措辞一致）：
    脚本问题 / 产品缺陷 / 环境或数据问题
"""

from __future__ import annotations

import os
import re

import core.store as store

# ---------------------------------------------------------------- 用例读取
_CASE_COLS = ("用例编号", "用例标题", "测试步骤", "预期结果", "优先级",
              "页面菜单", "模块", "前置条件", "备注")


def read_cases(path: str) -> list[dict]:
    """读用例 xlsx：**每个**含「用例标题」表头的 sheet 都读并合并（跳过需求背景页）。

    与 core/agents/case_agent/spec.read_workbook 同构：按模块拆成多 sheet 的用例集
    不能只读第一个 sheet，否则其余模块的用例会静默丢失。
    sheet 名回填「模块」；「页面菜单」列为空时也回填 sheet 名（有值则保留原文）。
    「备注」必须读（2026-11-02 真机抓到）：句级待确认契约的读取端
    `pending_mark.pending_lines` 只认备注列（「待产品确认（T-xx）…·预期第N句」），
    这列丢了，脚本生成链路的句级判死就整体失效，待确认预期全被当硬真值断言。
    """
    import openpyxl

    wb = openpyxl.load_workbook(path, data_only=True)
    out: list[dict] = []
    for ws in wb.worksheets:
        heads = [str(cell.value).strip() if cell.value is not None else ""
                 for cell in ws[1]]
        if "用例标题" not in heads:
            continue                      # 封面 / 需求背景 / 说明页
        idx = {h: heads.index(h) + 1 for h in heads
               if h and h in _CASE_COLS + ("用例编号",)}
        for r in range(2, ws.max_row + 1):
            title = ws.cell(r, idx["用例标题"]).value
            if not title or not str(title).strip():
                continue
            row: dict = {}
            for col, c in idx.items():
                val = ws.cell(r, c).value
                row[col] = "" if val is None else str(val).strip()
            row["模块"] = ws.title                              # sheet 名即模块
            row["页面菜单"] = row.get("页面菜单") or ws.title     # 空才回填
            row["_sheet"] = ws.title
            out.append(row)
    return out


def case_project(path: str) -> str:
    """【项目名】-UI测试用例-20261026.xlsx -> 项目名。"""
    m = re.search(r"【(.+?)】", os.path.basename(str(path)))
    return m.group(1) if m else "未命名项目"


def script_project(script: str) -> str:
    """projects/<项目>/scripts/ui/xxx.py 或 runs/<时间戳>/script.py -> <项目>。"""
    m = re.search(r"projects/([^/]+)/(?:scripts|runs)/",
                  str(script).replace(os.sep, "/"))
    return m.group(1) if m else "未命名项目"


def guard_script_path(path: str) -> str | None:
    """只允许操作平台归档目录里的脚本（scripts/ 或 runs/<时间戳>/），拒绝任意文件读写。"""
    if not path or not os.path.exists(path):
        return "脚本文件不存在"
    real = os.path.realpath(path)
    base = os.path.realpath(store.PROJECTS_DIR) + os.sep
    norm = str(path).replace(os.sep, "/")
    ok_dir = "/scripts/" in norm or "/runs/" in norm
    if not real.startswith(base) or not ok_dir:
        return "脚本不在平台归档目录（projects/*/scripts/ 或 runs/）内，拒绝操作"
    return None


# ---------------------------------------------------------------- 执行计划
def build_plan(case_file: str, base_url: str, browser: str,
               script: str = "", automatable: list[str] | None = None,
               skipped: list[dict] | None = None,
               risks: list[dict] | None = None) -> dict:
    """执行计划 = 做什么 + 打到哪 + 影响范围 + 已知风险，人工按它点头。"""
    names = list(automatable or [])
    cases: list[dict] = []
    if case_file and os.path.exists(case_file):
        cases = read_cases(case_file)
    pages = sorted({c.get("页面菜单") or c.get("模块") or c.get("_sheet", "")
                    for c in cases} - {""})
    return {
        "case_file": case_file,
        "project": case_project(case_file) if case_file else "未命名项目",
        "base_url": base_url,
        "browser": browser or "chromium",
        "total_cases": len(cases),
        "to_run": len(names) if names else len(cases),
        "skipped": skipped or [],
        "pages": pages,
        "scope": ("仅访问用例「页面菜单」列出的页面：" + "、".join(pages)) if pages
                 else "仅访问被测地址首页",
        "script": script,
        "risks": risks or [],
        "actions": ["生成/复用 playwright 脚本",
                    "用平台 .venv 解释器执行 pytest",
                    "失败时先诊断，仅修脚本侧定位器（单处最多 2 次）",
                    "产出 allure-lite 报告与执行记录"],
        "reversible": "只读操作：不删除、不提交被测系统表单，不修改用户数据",
    }


# ---------------------------------------------------------------- 脚本风险
_NO_LOCAL = re.compile(r"https?://(?!127\.0\.0\.1|localhost)[\w.-]+", re.I)
_CRED = re.compile(r"(?:password|passwd|pwd|token|secret)\s*=\s*['\"][^'\"]+", re.I)
_SYSCALL = re.compile(r"\b(?:os\.system|os\.remove|os\.rmdir|subprocess|shutil\.|"
                      r"requests\.(?:get|post)|eval\(|exec\()")


def scan_script(text: str) -> list[dict]:
    """扫生成脚本的越界项：凭据、外网地址、系统调用、未翻译动作。"""
    risks: list[dict] = []
    if _CRED.search(text or ""):
        risks.append({"level": "high", "rule": "凭据硬编码",
                      "evidence": _short(_CRED.search(text).group(0))})
    for m in _NO_LOCAL.finditer(text or ""):
        risks.append({"level": "high", "rule": "访问非本机地址",
                      "evidence": _short(m.group(0))})
        break
    m = _SYSCALL.search(text or "")
    if m:
        risks.append({"level": "high", "rule": "系统调用/外网请求",
                      "evidence": _short(m.group(0))})
    todo = (text or "").count("# TODO")
    if todo:
        risks.append({"level": "mid", "rule": "存在未翻译动作",
                      "evidence": f"{todo} 处 # TODO，需人工确认定位器"})
    return risks


# ---------------------------------------------------------------- 修复边界
_EXPECT_FN = re.compile(r"\.(to_[a-z_]+)\(")
_STR_LIT = re.compile(r"'([^'\\]*)'|\"([^\"\\]*)\"")
_BANNED_NEW = ("import os", "import subprocess", "import shutil", "import requests",
               "os.system", "subprocess.", "shutil.", "requests.", "eval(", "exec(")


def _expected_literals(text: str) -> set[str]:
    """取断言里「期望值」的字符串字面量（to_have_text/to_contain_text/...）。"""
    out: set[str] = set()
    src = text or ""
    for m in _EXPECT_FN.finditer(src):
        if not m.group(1).startswith(("to_contain", "to_have")):
            continue
        depth, buf, i = 1, "", m.end()
        while i < len(src) and depth:
            ch = src[i]
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0:
                    break
            buf += ch
            i += 1
        for a, b in _STR_LIT.findall(buf):
            out.add(a or b)
    return out


def guard_repair(old: str, new: str) -> str | None:
    """修复红线校验：返回拒绝原因，None 表示允许。"""
    if not (old or "").strip():
        return "old 不能为空：必须给出脚本里已有的原文片段"
    if not (new or "").strip():
        return "new 不能为空：直接删掉动作不是修复"
    if "assert " in new and "assert " not in old:
        return "禁止新增 assert 断言（修复只能改定位器/等待/数据映射）"
    if "# 预期" in new and "# 预期" not in old:
        return "禁止新增「# 预期」注释：产品预期不能改"
    if any(w in new for w in _BANNED_NEW) and not any(w in old for w in _BANNED_NEW):
        return "禁止在脚本里引入系统调用/网络请求/第三方依赖"
    lost = _expected_literals(old) - _expected_literals(new)
    if lost:
        return ("禁止修改产品断言预期：期望值 " + "、".join(sorted(lost))
                + " 被改动；判为产品缺陷时应只报告不改码")
    return None


# ---------------------------------------------------------------- 失败定性
_RULES = (
    ("环境或数据问题", 0.9, (
        "ERR_CONNECTION_REFUSED", "net::ERR_", "Name or service not known",
        "Executable doesn't exist", "BrowserType.launch", "playwright install",
        "ModuleNotFoundError", "FileNotFoundError", "No such file or directory",
        "ECONNREFUSED"), "先恢复环境（服务/浏览器/依赖/数据文件）再复跑，不要改脚本"),
    ("脚本问题", 0.85, (
        "Timeout 30000ms exceeded", "Timeout 5000ms exceeded", "Timeout 10000ms exceeded",
        "strict mode violation", "resolved to 0 elements", "element is not visible",
        "intercepts pointer events", "not attached to the DOM", "Locator expected to be"),
     "定位器/等待策略问题：改 locator 或等待，不改断言，改完复跑"),
    ("产品缺陷", 0.8, (
        "Expected string", "Received string", "expected to contain text",
        "expected to have text", "expected to have value", "expected to have URL"),
     "界面文案/状态与预期不符：按疑似缺陷上报（复现步骤+预期/实际），禁止改断言"),
)


def classify(output: str) -> dict:
    """按关键字把失败定性为 脚本 / 产品 / 环境，并给出命中证据。"""
    text = str(output or "")
    hits = []
    for cat, conf, kws, advice in _RULES:
        got = [k for k in kws if k.lower() in text.lower()]
        if got:
            hits.append({"category": cat, "confidence": conf,
                         "keywords": got[:4], "advice": advice})
    if not hits:
        return {"category": "脚本问题", "confidence": 0.4, "keywords": [],
                "evidence": _tail_lines(text), "advice":
                "未能自动定性：按定位器/等待问题排查，并人工确认是否为产品缺陷"}
    hits.sort(key=lambda h: -h["confidence"])
    top = hits[0]
    evidence = []
    for k in top["keywords"]:
        line = next((ln.strip() for ln in text.splitlines()
                     if k.lower() in ln.lower()), "")
        if line:
            evidence.append(_short(line, 180))
    return {
        "category": top["category"],
        "confidence": round(0.6 if len(hits) > 1 else top["confidence"], 2),
        "keywords": top["keywords"],
        "evidence": evidence[:4] or _tail_lines(text),
        "also_matched": [h["category"] for h in hits[1:]],
        "advice": top["advice"],
    }


def pytest_counts(out: str) -> dict:
    """从 pytest 结尾摘要里取通过/失败/错误/跳过数与耗时。"""
    def num(pat: str) -> int:
        m = re.search(pat, out or "")
        return int(m.group(1)) if m else 0
    dur = re.search(r"in ([\d.]+)s", out or "")
    return {"passed": num(r"(\d+) passed"), "failed": num(r"(\d+) failed"),
            "errors": num(r"(\d+) error"), "skipped": num(r"(\d+) skipped"),
            "duration": dur.group(1) if dur else ""}


def _tail_lines(text: str, n: int = 6) -> list[str]:
    """没有命中关键字时给出错误尾部，至少让人能看到原文。"""
    lines = [ln.strip() for ln in str(text or "").splitlines()
             if ln.strip() and not ln.startswith(("=", "-"))]
    return [_short(ln, 180) for ln in lines[-n:]]


def _short(text: str, limit: int = 120) -> str:
    flat = re.sub(r"\s+", " ", str(text)).strip()
    return flat if len(flat) <= limit else flat[:limit] + "…"
