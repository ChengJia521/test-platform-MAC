"""上传数据文件解析：项目 data/ 扫描 + 模块匹配 + 场景断言词表。

2026-10-26 改造：不再写死 `DATA_FILE_MAP`。生成 UI 脚本时按
`data/projects/<项目名>/data/*.xlsx` 的**真实文件**决定上传什么数据：

1. 模块匹配：文件名 与 用例「页面菜单/模块」做中文字符覆盖率打分，
   一个文件只归覆盖率最高、且 ≥ `_MATCH_FLOOR` 的那个模块（全局互斥，
   避免「实时位置」同时命中单车模块和批量模块）；
2. 场景断言：按文件名通用词表识别（结果均异常 > 超限 > 空值/未配置 >
   异常/错误 > 正向），不在词表内的只上传、留 TODO，不臆造断言；
3. 降级：project 为空或项目 data/ 下没有 xlsx 时退回旧写死映射
   `LEGACY_DATA_FILE_MAP` 并加 TODO，绝不抛异常。

`step_patterns` 只产出占位符 `UPLOAD_TOKEN`，真正的文件表达式由
`generate()` 逐用例替换：参数化用例写 `batch_file`，普通用例写文件名。
两者都经脚本里的 `_data_dir()` 解析——pytest 的工作目录是**平台根目录**
（web/app2.py `_run_pytest(cwd=store.ROOT)`），裸相对 `data/` 会指错地方，
所以按 `__file__` 找同级 `data/`（一次执行的 run 目录）。
"""

from __future__ import annotations

import os
import re

# 场景词表与场景断言拆到 data_scenario.py（单文件 ≤300 行）：这里原样再导出，
# 历史调用 `_df.scenario(...)` / `_df.scenario_asserts()` / `_df._quote(...)` 不用改。
from core.ui.data_scenario import (MAX_ROWS, SCEN_LABEL, _quote,  # noqa: F401
                                   scenario, scenario_asserts)

UPLOAD_TOKEN = "__UPLOAD_FILE__"  # step_patterns 落占位符，generate() 负责替换
# 参数化用例的数据文件名：模块级 step 函数读不到测试函数的参数 batch_file
# （作用域在测试函数里），必须经模块级 `_BATCH_FILE` 传进去，
# 否则会以 NameError: name 'batch_file' is not defined 收场（2026-10-28 真机）。
PARAM_EXPR = "os.path.join(_data_dir(), _BATCH_FILE)"
PARAM_BIND = "    global _BATCH_FILE\n    _BATCH_FILE = batch_file"
_MATCH_FLOOR = 0.6      # 模块名与文件名的字符覆盖率下限，低于它算「不像该模块」

# 上传数据目录解析：脚本内联定义（见 data_consts），不写死任何绝对路径。
_UPLOAD_HELPER = '''# 上传数据目录：优先脚本同级 data/（一次执行的 run 目录，core/runs.copy_data 已把
# 项目 data/ 拷进去），退到项目 data/（Agent 归档在 projects/<项目>/scripts/ui/）。
# pytest 工作目录是平台根目录，所以不能用裸相对路径。
def _data_dir():
    here = os.path.dirname(os.path.abspath(__file__))
    for d in (os.path.join(here, "data"),
              os.path.join(here, "..", "..", "data")):
        if os.path.isdir(d):
            return os.path.abspath(d)
    return os.path.join(here, "data")

'''

# 旧写死映射：仅在「项目 data/ 无可用 xlsx」时降级使用，不要再新增条目。
LEGACY_DATA_FILE_MAP = (
    ("批量查询-实时位置", "real_time_batch.csv"),
    ("批量查询-历史轨迹", "history_batch.csv"),
)


# ------------------------------------------------------------ 基础工具
def upload_expr(fname: str) -> str:
    """单文件上传表达式：由 _data_dir() 定位到运行目录下的 data/ 再拼文件名。"""
    return f"os.path.join(_data_dir(), {_quote(fname)})"


def project_data_dir(project: str) -> str:
    if not project:
        return ""
    from core import store
    return os.path.join(store.project_dir(project), "data")


def scan_files(project: str) -> list[str]:
    """项目 data/ 下的 xlsx 文件名（排序）；目录不存在或为空返回 []。"""
    d = project_data_dir(project)
    if not d or not os.path.isdir(d):
        return []
    return sorted(f for f in os.listdir(d)
                  if f.lower().endswith(".xlsx")
                  and os.path.isfile(os.path.join(d, f)))


# ------------------------------------------------------------ 模块匹配
def _chars(s: str) -> set[str]:
    return {c for c in str(s) if c.isalnum() or "\u4e00" <= c <= "\u9fff"}


def coverage(module: str, fname: str) -> float:
    """模块名字符被文件名覆盖的比例 = 「这个文件像不像该模块的数据」。"""
    mod = _chars(module)
    if not mod:
        return 0.0
    return len(mod & _chars(os.path.splitext(fname)[0])) / len(mod)


def assign(modules, project: str = "") -> dict[str, list[str]]:
    """一个文件只归一个模块：取覆盖率最高的模块，需 ≥ _MATCH_FLOOR。

    并列时取更长的模块名：父子模块（「车辆查询」⊂「车辆查询-批量结果列表」）
    字符集是包含关系，全命中时覆盖率同为 1.0，先到先得会让子模块永远抢不到
    文件（2026-10-28 子集 test_17 结构性 skip 的根因）；长名匹配更具体。
    """
    mods: list[str] = []
    for m in modules:
        if m and m not in mods:
            mods.append(m)
    out: dict[str, list[str]] = {m: [] for m in mods}
    for f in scan_files(project):
        best, score, best_n = "", -1.0, -1
        for m in mods:
            c = coverage(m, f)
            n = len(_chars(m))
            if c > score + 1e-9 or (abs(c - score) <= 1e-9 and n > best_n):
                best, score, best_n = m, c, n
        if best and score >= _MATCH_FLOOR:
            out[best].append(f)
    return out


def legacy_file(module: str) -> str:
    mod = str(module or "")
    for key, fname in LEGACY_DATA_FILE_MAP:
        if key in mod:
            return fname
    return ""


def plan(modules, project: str = "") -> dict[str, dict]:
    """模块 → {"files": [...], "source": "project"|"legacy"|"none", "rows": {名: 行数}}。

    rows 只对项目真实文件统计：文件名看不出场景时，用「数据行 > MAX_ROWS」兜底
    判成超限场景（如「批量查询模板-20261026.xlsx」101 行）。
    """
    mods: list[str] = []
    for m in modules:
        if m and m not in mods:
            mods.append(m)
    real = assign(mods, project)
    out: dict[str, dict] = {}
    for m in mods:
        files = real.get(m) or []
        if files:
            base = project_data_dir(project)
            out[m] = {"files": files, "source": "project",
                      "rows": {f: rows_of(os.path.join(base, f)) for f in files}}
            continue
        lf = legacy_file(m)
        out[m] = {"files": [lf] if lf else [], "source": "legacy" if lf else "none"}
    return out


def rows_of(path: str) -> int:
    """数据行数（首行当表头跳过）；读不到返回 0，不抛异常。"""
    try:
        import openpyxl
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        try:
            ws = wb.worksheets[0]
            return sum(1 for r in ws.iter_rows(min_row=2, values_only=True)
                       if any(str(v).strip() for v in r if v is not None))
        finally:
            wb.close()
    except Exception:  # noqa: BLE001  数据文件读不了不该阻断脚本生成
        return 0


def _wants_history(step: str) -> bool:
    """这条用例的上传是不是发生在「批量查询-历史轨迹」页签上。

    两种口径都认：①步骤原文里的页签名「批量查询-历史轨迹」；②翻译后上传行
    的 tab 参数 `'历史轨迹'`（generate() 传入的是翻译后 body，页签全名未必还在）。
    不认标题——标题里的「历史轨迹」在实时模块的用例里也会出现。
    """
    s = str(step or "")
    return bool(re.search(r"批量查询[-－]\s*历史轨迹", s)
                or re.search(r"'历史轨迹'", s))


# 文件名点名的**字段**：用例正文没提到这个字段，就不能把该文件给它。
# 真机 run 20261029-203759：新建「开始时间为空-异常.xlsx」后，它与「各数据异常.xlsx」
# 同属 invalid 场景，「结束时间为空 / 时间跨度超过7天 / 阈值非正整数」等 8 条用例
# 被最长公共子串（「开始时间」4 字）抢走 → 6 条变 skip、2 条变 failed（基线全绿）。
_FIELDS = ("开始时间", "结束时间", "车牌号", "车牌颜色", "停车时长", "时间跨度", "阈值")
# 文件名点名的**状态**（为空/格式/跨度/…）：连一个都不在用例正文里 → 换错数据。
# 「开始时间为空」与「开始时间在6个月之前」共享字段名，只有状态能区分开
# （run 203759 test_65 就是被这条漏判抢走的）。
_STATES = ("为空", "留空", "未配置", "未填充", "缺失", "格式", "跨度",
           "非正整数", "超过", "阈值")
# 只有「一案一模板」才用的强区分词：文件名带它、用例正文却没提 → 必定选错。
# 不加这条：67「结束时间等于开始时间」会被「开始时间6个月前」模板抢走（都含「开始时间」，
# 公共子串 4 字达标），断言退化成「有未通过行」的弱判定。
_STRICT = ("个月", "跨度", "非正整数", "小于", "大于")


def _field_conflict(fname: str, text: str) -> bool:
    """文件名与用例正文**指向的不是同一个数据问题** → 不能选它。

    两条判据（任一成立即冲突）：
    ① 文件名点名字段 X，正文压根没提 X（「开始时间为空」的模板给「结束时间为空」用例）；
    ② 文件名带状态词，但这些状态词一个都不在正文里（给「开始时间在6个月之前」用例）。
    「各数据异常」这类混合模板不带字段/状态词，永远不冲突（它是通用兜底）。
    """
    name = os.path.splitext(str(fname))[0]
    body = str(text or "")
    if any(f in name and f not in body for f in _FIELDS):
        return True
    states = [s for s in _STATES if s in name]
    if states and not any(s in body for s in states):
        return True
    strict = [s for s in _STRICT if s in name]
    return bool(strict) and not any(s in body for s in strict)


def _affinity(fname: str, text: str) -> int:
    """文件名与用例正文的最长公共子串长度 = 「这个文件是不是**这个场景**的」。

    同场景多模板时会撞车：历史轨迹模块里「各数据异常.xlsx」（17 行混合错误）与
    「开始时间为空-异常.xlsx」（1 行错）同属 invalid，`pick` 只能返回空 → 用例被
    skip 或错配（真机 run 20261029-202019 test_03 拿到「各数据异常」后校验页根本没有
    「开始时间为空」那一行）。用正文里的场景词（「开始时间为空」）去挑，最长公共
    子串最长者胜。
    """
    a, b = os.path.splitext(str(fname))[0], str(text or "")
    best = 0
    for i in range(len(a)):
        for j in range(i + best + 1, len(a) + 1):
            if a[i:j] in b:
                best = j - i
            else:
                break
    return best


def pick(files, title: str, rows: dict | None = None, module: str = "",
         step: str = "", extra: list[str] | None = None) -> str:
    """给单条用例挑唯一同场景的数据文件；0 个候选返回 ""（宁可让人补数据）。

    多候选按 模块覆盖率 → 正文相关度 → 通用模板 → 名字最短 逐级收敛；
    错配的数据会让断言假通过或假失败，比空更难查，但「已有基础模板却因
    新增装饰模板而放弃绑定」是误伤（2026-11-02 实测）。
    历史轨迹修正（2026-10-29 test_57 实测）：上传发生在历史轨迹页签时，优先
    模块内含「历史轨迹」的文件；没有就从全项目（extra）借，还借不到才返回空。
    """
    want = scenario(str(title))
    if want == "unknown":
        return ""
    rows = rows or {}
    pool = list(files)
    if _wants_history(step):
        hist = [f for f in pool if "历史轨迹" in f]
        if not hist:
            hist = [f for f in (extra or []) if "历史轨迹" in f]
        pool = hist
    hits = [f for f in pool if scenario(f, rows.get(f, 0)) == want]
    # 先剔掉「点名了用例没提的字段」的文件（开始时间为空 的模板不给 结束时间为空 用例），
    # 全被剔掉说明该场景只剩通用模板，保持原样（不因这条过滤把整条用例打成 skip）。
    clean = [f for f in hits if not _field_conflict(f, title)]
    if clean:
        hits = clean
    if len(hits) > 1 and module:  # 同场景多候选：留模块名覆盖率最高的（并列才算不确定）
        hits = [f for f in hits if coverage(module, f) == max(coverage(module, g) for g in hits)]
    if len(hits) > 1:             # 仍并列：按用例正文的场景词挑（≥4 字才算有区分度）
        scored = [(_affinity(f, title), f) for f in hits]
        top = max(s for s, _f in scored)
        if top >= 4:
            hits = [f for s, f in scored if s == top]
    if len(hits) > 1:             # 还并列：多个模板都合规时收敛到「混合错误」通用模板；
        generic = [f for f in hits if "各数据" in f or "混合" in f]  # 没有就仍返回空
        if generic:
            hits = generic
    if len(hits) > 1:
        # 最终真平局：取名字最短的基础模板（装饰词多的早被 affinity 分走）。
        # 2026-11-02 run 171351：新增 100 行边界模板后 4 条正向用例因「多候选→空」被误伤。
        hits = sorted(hits, key=len)[:1]
    return hits[0] if hits else ""


# ------------------------------------------------------------ 生成侧接口
def _upload_line(module: str = "", tab: str = "") -> str:
    """上传语句占位行；真实文件表达式由 generate() 按用例替换 UPLOAD_TOKEN。

    2026-10-28 起走 `_upload()` 而不是裸 `_ready(input[type=file]).set_input_files()`：
    文件框只在「批量查询」面板里，面板没打开时它根本不在 DOM，等 15 秒必挂
    （真机 27 条用例同一个死法）。`_upload` 会先点开面板、切到 tab 再喂文件。
    tab 为空表示步骤没写模块（面板保持默认页签）。
    """
    args = f"{UPLOAD_TOKEN}, {tab!r}" if tab else f"{UPLOAD_TOKEN}"
    return f"    _upload(page, {args})"


def data_consts(need_upload: bool, need_placeholder: bool = False) -> str:
    """文件级上传常量；本批没有上传步骤时返回空串。"""
    if not need_upload:
        return ""
    out = _UPLOAD_HELPER
    if need_placeholder:
        out += ('DATA_PATH = os.path.join(_data_dir(), "TODO_upload_data.xlsx")'
                "  # TODO: 未映射模块的上传数据文件，请替换\n")
    return out + "\n\n"
