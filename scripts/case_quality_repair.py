"""交付前预期结果质量返修：把 V3(无落点)/V9(照抄PRD) 用例的预期改写成可判定断言。

只改「预期结果」一列；标题/步骤/前置/数值一字不动。判据(case_validity)不改。
模型任何失败或不达标都按原样落库，调用方无需判断。

用法：
  .venv/bin/python scripts/case_quality_repair.py <xlsx> --requirement <需求.md> [--out <新xlsx>] [--check]
  --check  只体检并打印 will-fix 条数，不调用模型
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from openpyxl import load_workbook  # noqa: E402
from core.env_bootstrap import load  # noqa: E402
from core.generator.case_validity import judge_batch, _LAND, _lines  # noqa: E402
from core.generator.case_generator import chat  # noqa: E402
from core.agents.case_agent.graph_util import parse_json_array  # noqa: E402

_PASS1_CHUNK = 15  # pass1 每批条数：实证整批 151 条输出会被截断
MODEL = "opencode_go:deepseek-v4.1-flash"
TIMEOUT = 180
COL_TITLE, COL_STEP, COL_EXPECT = "用例标题", "测试步骤", "预期结果"
# V1（步骤与预期条数不等）/ V10（悬空断言）也交给 pass1 一起改写：这两类是「预期没按步骤
# 逐条写」，跟 V9 同源，单独写对齐器只能补空话，改写一次就同时消掉三个判据。
BAD = {"V3", "V9", "V1", "V10"}
# 本地定义，避开 case_validity_gate 顶层 sys.stdout 替换的导入副作用（破坏 pytest capture）
COLS = ["用例编号", "用例标题", "前置条件", "测试步骤", "预期结果",
        "优先级", "备注", "页面菜单", "测试结果", "截图"]


def read_cases(path: str) -> list[dict]:
    wb = load_workbook(path, read_only=True, data_only=True)
    out = []
    for ws in wb.worksheets:
        head = [str(c.value or "").strip() for c in ws[1]]
        if head[:5] != COLS[:5]:
            continue
        for row in ws.iter_rows(min_row=2, values_only=True):
            if not row or not row[0]:
                continue
            out.append({COLS[i]: (row[i] if i < len(row) else "") for i in range(len(COLS))})
    wb.close()
    return out

# 只按步骤逐条补预期；绑定步骤里的真实控件/取值；不照抄 PRD 功能描述句。
SYSTEM = """你是测试用例预期结果改写器。只输出JSON数组，数组外无任何文字：[{"用例标题":"<原样>","预期结果":"<改写后>"}]
核心原则：按测试步骤逐条补齐预期——每条步骤都要有一条对应预期，预期条数≥步骤条数；每条预期把对应步骤里的真实控件名/取值绑进来做具体断言。
规则：
1. 用例标题与输入完全一致（定位键）。
2. 只改预期结果；步骤/业务动作/字段/数值一字不动。
3. 预期按步骤顺序逐条编号 1、2、3…，每条预期主语是对应步骤操作的对象，取值用「」包住步骤里的真实值，状态写清选中/未选中、显示/隐藏、条数。需求原文里用弯引号“”引用的文案必须原样保留弯引号，不要转成「」（无出处的文案转直角引号会被判为不可溯源）。
4. 每一条预期都必须自带至少一个能直接在页面看到的可核落点：阿拉伯数字、「真实取值」、或"显示/展示/加载/回显/保持不变/一致/置灰/可见/提示/不显示"等状态词。
5. 描述系统内部动作或机制（回到第一页、保持未丢失、地址栏为、下钻、打点、回写、取数、锁定、回填）时，改写成用户在页面上实际看到的结果，例如"分页显示第 1 页""三个区域显示内容保持不变""地址栏显示的值与配置一致""地图显示对应车辆点位""字段回显真实取值""相关字段置灰不可编辑"。落点必须是原文语义的等价表述，不得凭空编造数值或控件名；需求与步骤都没有页面表现的，追加"（页面表现【待确认】）"。
6. 禁止「页面可见/系统正常/显示XX页面」空话，禁止照抄PRD功能描述句。
7. 不编造步骤和需求里都没有的数值；缺的写「【待确认】」"""

# pass2：pass1 改不动的顽固裸行，只挑该行聚焦逐行改写（行级输入比整用例更易引导模型补落点）
SYSTEM2 = """你是预期结果逐行修订器。输入是若干条"缺少可核落点"的预期行及其所属用例的步骤。只输出JSON数组，数组外无任何文字：[{"用例标题":"<原样>","原行":"<原样>","新行":"<改写后>"}]
要求：
1. 只改"原行"指定的那一行，保持语义完全等价，不增不减业务信息。
2. "新行"必须含至少一个能直接在页面看到/核到的落点：阿拉伯数字 / 「真实取值」/ 显示 / 展示 / 保持不变 / 一致 / 置灰 / 不显示 / 可见 / 提示 等词。
3. 内部动作词（切换为/下钻/打点/回写/等于/保持未丢失/横轴切换）改写成等价的页面可见结果。
4. 不得编造步骤和需求里没有的数值或控件名；确实只有后台机制、无页面表现可写的，新行末尾写"（页面表现【待确认】）"。
5. 用例标题、原行与输入完全一致（定位键）。"""


def _ask(system: str, items: list[dict], model: str) -> tuple[list[dict], str]:
    """调模型改写，最多 3 次；返回 (解析后的数组, 错误信息)。"""
    err = ""
    for _ in range(3):
        try:
            body, _cost = _with_deadline(lambda: chat(
                model,
                [{"role": "system", "content": system},
                 {"role": "user", "content": json.dumps(items, ensure_ascii=False)}],
                timeout=TIMEOUT,
            ), TIMEOUT + 20)
            raw = ((body.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
            data = parse_json_array(raw) if raw.strip() and "_err" not in body else []
            if data:
                return data, ""
            err = "改写结果为空/无法解析"
        except Exception as e:  # noqa: BLE001
            err = f"模型调用失败（{type(e).__name__}）"
    return [], err


def _with_deadline(fn, seconds: int):
    """跑 fn，最多等 seconds 秒；超时抛 TimeoutError，线程留着被进程回收。

    为什么不能用 urllib 的 timeout：网关会一直发心跳，每次读到字节都会重置
    socket 超时，实测一个请求卡了 2 小时还没抛 —— 只有墙钟截止能兜住。
    """
    box: dict = {}

    def run():
        try:
            box["r"] = fn()
        except Exception as e:  # noqa: BLE001
            box["e"] = e

    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(seconds)
    if t.is_alive():
        raise TimeoutError(f"超过 {seconds}s 未返回")
    if "e" in box:
        raise box["e"]
    return box["r"]


def _nsteps(case: dict) -> int:
    return len([x for x in str(case.get(COL_STEP) or "").splitlines() if x.strip()])


def _score(cases: list[dict], req: str) -> dict:
    return judge_batch(cases, req).get("by_rule", {})


def _bad(cases: list[dict], req: str) -> list[dict]:
    return [c for c in cases if BAD & set(judge_batch([c], req).get("by_rule", {}))]


def _bare(case: dict) -> list[str]:
    """该用例预期里仍无落点的裸行（剥编号前缀后判）。"""
    return [e for e in _lines(str(case.get(COL_EXPECT) or "")) if not _LAND.search(e)]


_NUM_RE = re.compile(r"\d+(?:\.\d+)?")


def _semantic_ok(old: str, new: str, step: str) -> bool:
    """语义闸：挡住「删光业务内容只塞个落点词」和「改数值」两类伪修复。

    判据：① 原行数值必须全部保留（防改数/丢数）；② 新行长度 ≥ 原行的 60%
    （防删内容塞「显示正常」这种空壳）。规则5 把内部动作改成等价页面可见结果
    本就会换词，所以不用词级比对。
    ponytail: 两个粗判据，不做语义向量；挡住明显伪修复即可。
    """
    old, new = str(old or ""), str(new or "")
    if not old or not new:
        return False
    for num in set(_NUM_RE.findall(old)):
        if num not in new:
            return False
    return len(new.strip()) >= len(old.strip()) * 0.6

SYSTEM3 = """你是测试用例的「预期可判定」改写器。给你一条用例的步骤、预期，以及预期抄自需求的那段原文，
请把预期改写成人工执行时能直接判 PASS/FAIL 的形式，业务含义不变。

输出 JSON 数组，元素 {"用例标题":"…","预期结果":"1. …\n2. …"}，数组外不写任何字。
硬要求：
1. 每条以观察动作开头，写出落点：页面显示什么 / 列表多少条 / 出现什么提示 / 哪个状态字段变成什么 / 哪个按钮置灰 / 跳到哪个页面。
2. 凡是照搬界面文案或需求原句，一律用「」括起来，例如 页面显示「未读消息自动弹出未读弹窗」；除引号里的界面文案外，任何一句与需求原文连续重合不得超过 18 个字。
3. 保留原预期里的业务实体、字段名与数值，不许删动作，不许只写「系统正常处理」。
4. 条数与步骤一致。"""


def _pending_marked(cases: list[dict]) -> list[dict]:
    """从用例里抽出带【待确认】标记的预期行——这些是「需外部补信息」，不算真修复，需单列并进台账。"""
    out = []
    for c in cases:
        for line in _lines(str(c.get(COL_EXPECT) or "")):
            if "待确认" in line:
                out.append({"用例标题": str(c.get(COL_TITLE) or ""), "行": line})
    return out


def repair(cases: list[dict], req: str, model: str = MODEL) -> dict:
    """返回 {"cases","changed","before","after","note"}。任何失败按原样返回。"""
    out = {"cases": cases, "changed": 0, "before": {}, "after": {}, "note": "", "pending": []}
    if not cases:
        return out
    before, after, t0 = _score(cases, req), None, time.time()
    out["before"] = {k: before.get(k, 0) for k in ("V3", "V9")}
    targets = _bad(cases, req)
    if not targets:
        out.update(after=out["before"], note="无需返修（无 V3/V9 用例）")
        return out

    # pass1：整用例逐条补预期
    items = [{COL_TITLE: c.get(COL_TITLE, ""), COL_STEP: str(c.get(COL_STEP) or ""),
              COL_EXPECT: str(c.get(COL_EXPECT) or ""), "步骤数": _nsteps(c)} for c in targets]
    # 分批返修：一次要塞上百条（冷链实测 151 条），模型输出超长会被截断成不可解析，
    # 整体放弃等于 0 条返修。按 _PASS1_CHUNK 切批，某批失败只丢该批。
    data, errs = [], []
    for i in range(0, len(items), _PASS1_CHUNK):
        part = items[i:i + _PASS1_CHUNK]
        print(f"[返修] pass1 {i // _PASS1_CHUNK + 1}/{(len(items) - 1) // _PASS1_CHUNK + 1}"
              f"（{len(part)} 条）", file=sys.stderr, flush=True)
        d, err = _ask(SYSTEM, part, model)
        if d:
            data.extend(d)
        else:
            errs.append(err or "模型返回不可解析")
    if not data:
        out.update(after=out["before"], note=f"{errs[:1] and errs[0] or '改写结果为空'}，按原样落库")
        return out
    by_title = {str(d.get(COL_TITLE) or "").strip(): str(d.get(COL_EXPECT) or "")
                for d in data if d.get(COL_TITLE) and d.get(COL_EXPECT)}
    fixed = []
    for c in cases:
        cc = dict(c)
        new = by_title.get(str(c.get(COL_TITLE) or "").strip())
        if new:
            cc[COL_EXPECT] = new
        fixed.append(cc)
    after = _score(fixed, req)

    # pass2：pass1 改不动的顽固裸行，按 (标题,原行) 聚焦逐行改写；str.replace 保留原编号前缀。
    # ponytail: pass2 固定再跑 1 轮（观察残留是同一批 6 条，多轮无新增收益）；需递归时再加循环。
    if after.get("V3", 0):
        bare_items = []
        for c in fixed:
            if "V3" not in set(judge_batch([c], req).get("by_rule", {})):
                continue
            for line in _bare(c):
                bare_items.append({COL_TITLE: c.get(COL_TITLE, ""), "原行": line,
                                   COL_STEP: str(c.get(COL_STEP) or "")})
        if bare_items:
            d2, _ = _ask(SYSTEM2, bare_items, model)
            fixes = {}
            for d in d2:
                t = str(d.get(COL_TITLE) or "").strip()
                o, n = str(d.get("原行") or "").strip(), str(d.get("新行") or "").strip()
                # 语义闸：改写的行必须保住原行业务实体，挡住「删内容塞状态词」的伪修复
                if t and o and n and _semantic_ok(o, n, ""):
                    fixes.setdefault(t, {})[o] = n
            if fixes:
                fixed2 = []
                for c in fixed:
                    cc = dict(c)
                    exp = str(cc.get(COL_EXPECT) or "")
                    for o, n in fixes.get(str(c.get(COL_TITLE) or "").strip(), {}).items():
                        exp = exp.replace(o, n)
                    cc[COL_EXPECT] = exp
                    fixed2.append(cc)
                after2 = _score(fixed2, req)
                # 复检：pass2 只有让 V3 下降才接受，改坏就丢弃 pass2 结果
                if after2.get("V3", 0) < after.get("V3", 0):
                    fixed, after = fixed2, after2


    # pass3：V9「预期照抄需求原文」逐条验收——pass1/pass2 的闸门是整批，模型把原文
    # 换个说法又抄一遍也能蒙混过去。这里对残留 V9 单条重写、单条复检：只有该条 V9
    # 消失且 V3 不增才接受。分批是必须的：冷链 70 条一次塞给模型只改写成功 1 条
    # （输出被截断/糊弄），改 8 条一批 + 失败项逐条重试一轮。
    # ponytail: 逐条重试最多 24 条，超过的留到下一轮返修；实测命中率够就不再扩。
    if after.get("V9", 0):
        import difflib

        req_n = re.sub(r"\s+", "", req or "")

        def _snip(text: str) -> str:
            exp = re.sub(r"\s+", "", str(text or ""))
            if not (req_n and exp):
                return ""
            m = difflib.SequenceMatcher(None, exp, req_n, autojunk=False) \
                .find_longest_match(0, len(exp), 0, len(req_n))
            return req_n[max(0, m.a - 80): m.b + 80] if m.size else ""

        def _item(c: dict) -> dict:
            return {COL_TITLE: c.get(COL_TITLE, ""), COL_STEP: str(c.get(COL_STEP) or ""),
                    COL_EXPECT: str(c.get(COL_EXPECT) or ""), "需求原文": _snip(c.get(COL_EXPECT))}

        def _accept(cc: dict, new: str) -> dict:
            trial = dict(cc)
            trial[COL_EXPECT] = new
            bad = set(judge_batch([trial], req).get("by_rule", {}))
            return trial if ("V9" not in bad and "V3" not in bad) else cc

        fixed3 = [dict(c) for c in fixed]
        todo = [i for i, c in enumerate(fixed3)
                if "V9" in set(judge_batch([c], req).get("by_rule", {}))]
        acc = 0
        for rnd, chunk in ((0, 8), (1, 1)):
            if rnd == 1:
                todo = todo[:24]
            if not todo:
                break
            pend = []
            for i in range(0, len(todo), chunk):
                part = todo[i:i + chunk]
                d3, _ = _ask(SYSTEM3, [_item(fixed3[k]) for k in part], model)
                m3 = {str(d.get(COL_TITLE) or "").strip(): str(d.get(COL_EXPECT) or "")
                      for d in (d3 or []) if d.get(COL_TITLE) and d.get(COL_EXPECT)}
                for k in part:
                    new = m3.get(str(fixed3[k].get(COL_TITLE) or "").strip())
                    if not new:
                        pend.append(k)
                        continue
                    trial = _accept(fixed3[k], new)
                    if trial is not fixed3[k]:
                        fixed3[k] = trial
                        acc += 1
                    else:
                        pend.append(k)
            todo = pend
        if acc:
            fixed = fixed3
            after = _score(fixed, req)

    changed = sum(1 for o, n in zip(cases, fixed)
                  if str(o.get(COL_EXPECT)) != str(n.get(COL_EXPECT)))
    out["after"] = {k: after.get(k, 0) for k in ("V3", "V9")}
    # 复检闸门：V3 必须下降且 V9 不许增加——改坏不如不改。
    # 用总数会被"V3 降1、V9 涨1"抵消蒙混过去（实测：pass1 引入 V9 照抄后 pass2 清了 V3，总数不变被误回滚）。
    btot = before.get("V3", 0) + before.get("V9", 0)
    atot = after.get("V3", 0) + after.get("V9", 0)
    keys = ("V3", "V9", "V1", "V10")
    dropped = any(after.get(k, 0) < before.get(k, 0) for k in keys)
    # V1/V10 允许在改写中波动：把一句整体预期拆成逐条本来就是 V1 的触发条件，
    # 只要 V3/V9 不变差就算有效改写，否则「修 V9 顺手拆出的 V1」会把整批回滚。
    no_worse = all(after.get(k, 0) <= before.get(k, 0) for k in ("V3", "V9"))
    if not (dropped and no_worse):
        out.update(note=f"改写无有效下降或恶化了指标（V3 {before.get('V3',0)}→{after.get('V3',0)} "
                        f"V9 {before.get('V9',0)}→{after.get('V9',0)}），整批回滚")
        return out
    pending = _pending_marked(fixed)
    out.update(cases=fixed, changed=changed, pending=pending,
               note=f"改写 {changed} 条，V3/V9 {btot}→{atot}，"
                    f"其中带【待确认】标记 {len(pending)} 行（需外部补信息，非真修复），"
                    f"耗时 {round(time.time()-t0,1)}s")
    return out


def _write_xlsx(src: str, dst: str, cases: list[dict]) -> None:
    from openpyxl import load_workbook
    wb = load_workbook(src)
    patched = 0
    for ws in wb.worksheets:
        head = [str(c.value or "").strip() for c in ws[1]]
        if head[:5] != COLS[:5]:
            continue
        idx = {str(r[1].value or "").strip(): r for r in ws.iter_rows(min_row=2)
               if r[1].value}
        for c in cases:
            row = idx.get(str(c.get(COL_TITLE) or "").strip())
            if row and len(row) >= 5:
                row[4].value = c[COL_EXPECT]
                patched += 1
    if not patched:
        raise RuntimeError("找不到可回填的用例行（表头/标题不匹配）")
    wb.save(dst)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("xlsx")
    ap.add_argument("--requirement", default="")
    ap.add_argument("--out", default="")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--model", default=MODEL)
    args = ap.parse_args()

    load()
    req = ""
    if args.requirement and os.path.exists(args.requirement):
        req = open(args.requirement, encoding="utf-8").read()
    cases = read_cases(args.xlsx)
    if not cases:
        print("未读到用例页")
        return 2
    if args.check:
        bad = _bad(cases, req)
        b = _score(cases, req)
        print(f"用例 {len(cases)} 条｜当前 V3={b.get('V3',0)} V9={b.get('V9',0)}｜待返修 {len(bad)} 条")
        return 0

    res = repair(cases, req, args.model)
    bf, af = res["before"], res["after"]
    print(f"用例 {len(cases)} 条｜V3 {bf.get('V3',0)}→{af.get('V3',0)}｜"
          f"V9 {bf.get('V9',0)}→{af.get('V9',0)}｜{res['note']}")
    if res["changed"] and args.out:
        _write_xlsx(args.xlsx, args.out, res["cases"])
        print(f"已写出：{args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
