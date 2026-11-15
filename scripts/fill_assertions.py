"""批量补断言：把「确定性规则转不出」的预期条目交给 LLM，结果落进断言缓存。

为什么不是逐条调 web_agent 的工具：300 条预期逐条跑模型既慢又不可复现。这里按
**模块分批**（一次 10 条）请模型产出 `expect(...)`，逐条过两道闸，然后写
`data/kb/assertions/<项目>.json`——生成期只读缓存，不再联网。

两道闸（比「模型说能转」可靠得多）：
1. `tools_recon._validate`：只允许 expect(...)、禁 import/eval/取值链、ast.parse；
2. **字面量守卫**：断言里每个字符串字面量必须是「预期原文 / 模块名」的子串，
   或白名单里的结构属性（active/selected/aria-selected/...）。
   这条挡掉的是「模型自己编页面文案/class 名」——编出来的断言在真机上必假失败，
   比没有断言更糟（报告会撒谎）。

转不了的（请求次数、时间格式、需要人工看图的）写成 skipped + 原因，
生成时会在断言区留 `# TODO: 需人工补断言（…）｜待补原因：…｜LLM 也转不了：…`。

用法：
    python scripts/fill_assertions.py            # 补全并把统计打出来
    python scripts/fill_assertions.py --stats    # 只看当前缓存与覆盖率
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

# 目标项目与用例文件由命令行给（--project / --xlsx），不再写死：
# 换项目只换参数。这里留空串，main() 里赋值后 _convert/_validate 才用得上
# ——那几个函数读的是模块级 PROJECT（RAG 检索与字面量守卫都要按项目走）。
XLSX = ""
PROJECT = ""
BATCH = 10                     # 一次请求里放多少条预期
# 结构属性白名单：这些不是「页面文案」，是元素状态的通用表达，允许不在原文中
_STRUCT = {"active", "selected", "aria-selected", "true", "false", "disabled",
           "readonly", "login", "checked", "expanded", "cursor"}


def _guess_xlsx(project: str) -> str:
    """没给 --xlsx 时，从项目目录挑一个 UI 用例文件（最新的优先）。

    约定：`data/projects/<项目>/cases/ui/*.xlsx`。只正常命中一个就返回它；
    多个时取 mtime 最新的，并在调用方打印出来让人确认——**不静默猜测**。
    """
    folder = ROOT / "data" / "projects" / project / "cases" / "ui"
    if not folder.is_dir():
        return ""
    files = [f for f in folder.glob("*.xlsx") if "result" not in f.stem]
    if not files:
        return ""
    newest = max(files, key=lambda f: f.stat().st_mtime)
    return str(newest.relative_to(ROOT))


def _load_env() -> None:
    """按 start.py 的方式注入 .env（平台代码自身不读 .env，脚本入口负责）。"""
    env = ROOT / ".env"
    if not env.is_file():
        return
    for line in env.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip())


def _pending(cases: list[dict]) -> tuple[list[dict], list[dict]]:
    """待补清单：[(text, modules, steps)]，以及已确定性的统计。"""
    from core.ui import assertion_map as am
    seen: dict[str, dict] = {}
    done = 0
    for c in cases:
        module = str(c.get("页面菜单", "") or c.get("模块", "") or "")
        steps = str(c.get("测试步骤", "") or "")
        for exp in am.split_expect(c.get("预期结果", "")):
            _code, kind, note = am._deterministic(exp, module)
            if kind != "todo":
                done += 1
                continue
            key = re.sub(r"\s+", " ", exp).strip()
            row = seen.setdefault(key, {"text": key, "modules": [], "steps": "",
                                        "note": note, "n": 0})
            if module and module not in row["modules"]:
                row["modules"].append(module)
            row["steps"] = (row["steps"] + "；" + steps)[:400]
            row["n"] += 1
    return list(seen.values()), [{"done": done}]


_PROMPT = """你在给一批 Playwright UI 测试补断言。预期条目来自测试用例文档，必须严格照它写。

规则（违反即作废）：
1. 只输出 `expect(...)`，一行一条，最多 2 行；只能用 page、re、_field；
2. 字符串字面量**必须从预期原文里原样截取**（可以是子串），不许改写、不许编造
   页面文案、不许写你没见过的 class 名或 URL。唯一例外：元素状态可以用
   active / selected / aria-selected="true" / disabled 这类通用属性名；
3. 断言要可观测，优先用原文里的文案：
   正文包含文案 → expect(page.locator("body")).to_contain_text("…")；
   输入框的值 → expect(_field(page, "字段名")).to_have_value("…")；
   某元素可见 → expect(page.get_by_text("…")).to_be_visible()；
   定位语法里的 body / button / input 属于选择器，不算页面文案，可以放心用；
3b. 原文只有流程描述（「条件录入成功」「页面重新加载完成」「保留车牌条件」）时，
   允许用**结构断言**表达同样的事实，不要硬编文案：
   字段被填上了 → expect(_field(page, "车牌号")).not_to_have_value("")；
   页面已到某功能 → expect(page).to_have_url(re.compile("vehicle-query"))；
   关键区域存在 → expect(page.locator("table").first).to_be_visible()；
   这类没有页面文案的断言算「弱断言」，请把 note 写成 "弱断言：…"；
4. 一条断言只判一件事；不要用 evaluate / inner_text / text_content；
5. 连页面文案都没有时，**优先给弱断言而不是 TODO**（弱断言也有价值）：
   响应/弹层出现 → expect(page.locator("body")).to_be_visible() 或者
   expect(page.locator("[role=dialog]")).to_be_visible()；
   文件选择被唤起 → expect(page.locator("input[type=file]")).to_have_count(1)；
   这类请把 note 写成 "弱断言：…"，说明它验证的是什么。
6. 只有连弱断言都表达不了（网络请求计数、轨迹线连续、布局重叠、本地文件内容比对、
   纯视觉观察）才 code 填 "# TODO"，并在 reason 里写清楚为什么。

知识检索（RAG，页面快照/历史金标命中的截断片段，只作真值参考）：
{rag}
若出现「RAG: 无命中」，说明页面快照没有相关文案：文案断言绝不允许出现在输出里，
只能给结构断言，或 code 填 "# TODO" 并说明「需人工确认页面文案」。

页面：{module}
待转条目：
{items}

只输出 JSON，形如：
{{"1": {{"code": "expect(page.locator(\\"body\\")).to_contain_text(\\"查询成功\\")", "note": "正文含成功文案"}},
  "2": {{"code": "# TODO", "reason": "预期只说流程完成，原文无可引用文案"}}}}
"""


def _ask(module: str, batch: list[dict]) -> dict:
    """一次模型调用 → {序号: {"code":..., "note":..., "reason":...}}。"""
    from core import rag
    from core.agents.web_agent.llm import get_llm
    items = "\n".join(
        "%d. 预期：%s\n   该用例步骤（真值可取自这里）：%s"
        % (i, r["text"], (r.get("steps") or "（无）")[:160])
        for i, r in enumerate(batch, 1))
    rag_lines = rag.context(PROJECT, " ".join([module] + [r["text"] for r in batch]))
    msg = get_llm().invoke(_PROMPT.format(module=module or "（未标注）", items=items,
                                          rag="\n".join(rag_lines)))
    raw = str(getattr(msg, "content", msg)).strip()
    raw = re.sub(r"^```[a-zA-Z]*\n?|```$", "", raw).strip()
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", raw, re.S)      # 模型爱加解释，捞出 JSON 主体
        if not m:
            return {}
        try:
            data = json.loads(m.group(0))
        except json.JSONDecodeError:
            return {}
    return data if isinstance(data, dict) else {}


# 这些函数的字符串参数才是「被断言的值/被定位的文案」——只有它们需要过守卫。
# `page.locator("body")`、`page.get_by_role("button")` 这类是定位语法，不是页面文案
# （初版没区分，把 body/button 全当臆造文案，115 条只放过 16 条）。
_VALUE_CALLS = {"to_contain_text", "to_have_value", "to_have_text", "to_have_url",
                "to_have_attribute", "get_by_text", "get_by_label",
                "get_by_placeholder", "get_by_role", "compile", "_field"}


def _norm(code: str) -> list[str]:
    """把模型输出归一成「一行一条 expect」：去围栏、中文分号/句号拆行、去行尾标点。"""
    s = re.sub(r"^```[a-zA-Z]*\n?|```$", "", str(code or "")).strip()
    s = s.replace("；", "\n").replace(";", "\n").replace("。\n", "\n")
    return [ln.strip().strip("。") for ln in s.splitlines() if ln.strip()]


def _guard(code: str, text: str, module: str, extra: str = "") -> tuple[str, str]:
    """字面量守卫：**被断言的值**必须能从原文/模块名/（唯一用例的）步骤里找到。

    extra 只在「这条预期在整个用例集里只出现一次」时传入（见 `_convert`）：
    同一句预期对应多条用例且数据不同（如「保留车牌条件」配不同车牌）时，
    用某条用例的步骤值去断言另一条，真机上必错——那种情况只认原文。
    """
    import ast
    try:
        tree = ast.parse(code)
    except SyntaxError as e:
        return "", f"语法错误：{e.msg}"
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        fname = getattr(node.func, "attr", None) or getattr(node.func, "id", None)
        if fname not in _VALUE_CALLS:
            continue
        args = list(node.args) + [kw.value for kw in node.keywords]
        for arg in args:
            for sub in ast.walk(arg):
                if not isinstance(sub, ast.Constant) or not isinstance(sub.value, str):
                    continue
                lit = sub.value.strip()
                if len(lit) < 2 or lit.lower() in _STRUCT:
                    continue
                if lit in text or (module and lit in module) or (extra and lit in extra):
                    continue
                return "", f"断言里的「{lit}」不在预期原文/步骤中（防臆造页面文案）"
    return code, ""


def _convert(rows: list[dict]) -> tuple[dict, dict]:
    """按模块分组跑模型 → ({text: (code, note)}, {text: reason})。"""
    ok: dict[str, tuple[str, str]] = {}
    bad: dict[str, str] = {}
    by_mod: dict[str, list[dict]] = {}
    for r in rows:
        by_mod.setdefault(r["modules"][0] if r["modules"] else "", []).append(r)
    for module, group in by_mod.items():
        for start in range(0, len(group), BATCH):
            chunk = group[start:start + BATCH]
            got = _ask(module, chunk)
            print("  · %s [%d-%d] 返回 %d 条" % (module[:10] or "未分类",
                                                start + 1, start + len(chunk), len(got)))
            for i, row in enumerate(chunk, 1):
                item = got.get(str(i)) or got.get(i) or {}
                code = str(item.get("code") or "").strip()
                if not code or code.startswith("#"):
                    bad[row["text"]] = str(item.get("reason") or "模型判定无法转成 expect")
                    continue
                # 同一句预期若对应多条用例（数据可能不同），不许借步骤里的值
                extra = (row.get("steps") or "") if row.get("n", 1) <= 1 else ""
                good, err = _accept(code, row["text"], module, extra)
                if err:
                    bad[row["text"]] = err
                    continue
                ok[row["text"]] = (good, str(item.get("note") or "")[:120])
    return ok, bad


def _snapshot_gate(code: str, text: str, module: str) -> tuple[str, str]:
    """页面证据守卫（阶段2 真值门）：文案断言字面量必须在快照或 RAG 命中里。

    与 _guard 分工：_guard 守「字面量来源」（预期原文/模块/唯一步骤，防编造），
    这里守「字面量的页面存在性」（快照/金标检索，防文档话术被当页面文案）。
    RAG 证据通道只认 snapshot/golden，不认预期原文（key 就是原文，防循环自证）。
    """
    from core import rag
    from core.ui import page_evidence as _ev
    from core.ui.assertion_map import _TEXT_LIT_RE
    lits = [l for l in _TEXT_LIT_RE.findall(code) if not _ev.has(l, PROJECT)]
    if not lits:
        return code, ""
    hits = rag.search(PROJECT, "%s %s" % (module, text), kinds=("snapshot", "golden"))
    rag_text = "\n".join(d["text"] for d in hits)
    left = [l for l in lits if l not in rag_text]
    if left:
        return "", ("RAG: 无命中（「%s」未见于页面快照与知识检索，"
                    "需人工确认页面文案）" % left[0])
    return code, ""


def _accept(code: str, text: str, module: str, extra: str = "") -> tuple[str, str]:
    """逐行校验：每行都必须单独是合法 expect；最多保留 2 行（一逻辑一条）。"""
    from core.agents.web_agent.tools_recon import _validate
    good: list[str] = []
    first_err = ""
    for raw in _norm(code):
        one, err = _validate(raw)
        if not err:
            one, err = _guard(one, text, module, extra)
        if not err:
            one, err = _snapshot_gate(one, text, module)
        if err:
            first_err = first_err or err
            continue
        good.append(one)
    if not good:
        return "", first_err or "模型返回的内容都不是合法 expect"
    return "\n".join(good[:2]), ""


def _report(project: str, cases: list[dict]) -> dict:
    """重新生成一次，按四类口径打印覆盖率。"""
    from core.ui.script_generator import generate
    rep: dict = {}
    _s, _skip = generate(cases, "http://127.0.0.1:9", project, report=rep)
    st = rep["assert_stats"]
    print("\n=== 断言四类口径 ===")
    print("预期条目 total      :", st["total"])
    print("  确定性 det        :", st["det"])
    print("  LLM 回填 llm      :", st["llm"])
    print("  结构弱断言 weak   : %d（另有 LLM 产出的弱断言 %d 条计入 llm）"
          % (st.get("weak", 0), st.get("llm_weak", 0)))
    print("  待补 todo         :", st["todo"])
    print("可判定 judgeable    : %d (%.1f%%)" % (st["judgeable"], st["coverage"] * 100))
    print("expect 物理行       :", st["expect_lines"],
          "（含可见性兜底 %d + 场景断言 %d）" % (st["weak_fallback"], st["scenario"]))
    print("零断言用例          :", len(st["cases_without_assert"]),
          st["cases_without_assert"][:5])
    print("观察类步骤          :", st.get("observe", 0), "条（读数留证，不产 TODO）")
    print("审计                :", rep["audit"]["counts"] or "0 违规")
    return st


def _arg(name: str, default: str = "") -> str:
    """读 `--name value` 或 `--name=value`；没给返回默认值。"""
    for i, a in enumerate(sys.argv):
        if a == name and i + 1 < len(sys.argv):
            return sys.argv[i + 1]
        if a.startswith(name + "="):
            return a.split("=", 1)[1]
    return default


def main() -> int:
    global PROJECT, XLSX
    _load_env()
    from core.agents.case_agent.spec import read_workbook
    from core.ui import assertion_cache as ac
    only_stats = "--stats" in sys.argv
    PROJECT = _arg("--project", PROJECT).strip()
    if not PROJECT:
        print("用法：python scripts/fill_assertions.py --project <项目名> "
              "[--xlsx <用例文件>] [--stats]")
        print("  项目名与侦察/生成时用的一致（data/projects/<项目>/），换项目只换参数。")
        return 2
    XLSX = _arg("--xlsx", "").strip() or _guess_xlsx(PROJECT)
    if not XLSX:
        print("找不到用例文件：请用 --xlsx 指定，或放到 "
              "data/projects/%s/cases/ui/ 下" % PROJECT)
        return 2
    if not (ROOT / XLSX).is_file():
        print("用例文件不存在：%s" % XLSX)
        return 2
    print("项目：%s\n用例：%s" % (PROJECT, XLSX))
    cases = read_workbook(str(ROOT / XLSX))
    cache = ac.Cache(PROJECT)
    if not only_stats:
        rows, _ = _pending(cases)
        todo = [r for r in rows if not cache.lookup(r["text"])]
        print("待补唯一预期 %d 条（缓存已有 %d 条）" % (len(todo), cache.stats()["cached"]))
        ok, bad = _convert(todo)
        for text, (code, note) in ok.items():
            weak = note.startswith("弱断言") or not any(
                ln and ln in text for ln in re.findall(r'"([^"]{2,})"', code))
            cache.put(text, code, note=note, module="", weak=weak)
        for text, reason in bad.items():
            cache.skip(text, reason)
        path = cache.save(model=os.environ.get("AGENT_MODEL", ""))
        print("写入 %s：新增可用 %d，判为不可转 %d" % (path, len(ok), len(bad)))
        if bad:
            print("不可转原因 top5：")
            for text, reason in list(bad.items())[:5]:
                print("  -", text[:36], "→", reason[:70])
    _report(PROJECT, cases)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
