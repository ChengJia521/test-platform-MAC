"""交付稿四项指标基线：给「再加一个 pass 值不值」一个可比较的分母。

为什么要有（2026-11-16 全局观察）：平台每遇一个缺陷就加一个后处理 pass，
`core/generator` 已经 91 个模块、单次落盘 158 个调用点，但没有任何量化回归口径——
改完只能单功能跑一次看 25 条，好坏凭感觉。四项指标各自对应一类真实缺陷：

    实测未命中   假字段（「异常-1」当查询字段那类）
    待确认率     模型不知道规格时铺的占位符
    兜底预期率   模型没给断言、由 case_shape 补「…后页面无报错提示」的行
    模块对齐率   模块名是否落在生成计划单元上（按页面切碎 / 自造名）

用法：
    .venv/bin/python scripts/case_baseline.py <交付稿.xlsx> [--project 项目名]
    .venv/bin/python scripts/case_baseline.py -m     # 自检

指标算的是「条数占比」，不评价内容对不对——内容评审仍要人做（用户口径：
AI 生成 → 人工评审样本 → 真机执行）。脚本只保证同一份稿子今天和下周算得一样。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.agents.case_agent import spec_io          # noqa: E402
from core.generator import fact_observed, gate      # noqa: E402
from core.ui.page_evidence import _PAGE_NOUN        # noqa: E402  通用 UI 构件名词表，复用不另写

# 交付前 write_workbook 会把【待确认】剥成「待确认：」（见 spec_io.strip_marks 接入），
# 只认带括号的形式，交付稿上会一律算成 0——那是口径瞎了，不是真没有问题。
PENDING = re.compile(r"【待确认】|待确认：|待真机|待核实")
# case_shape 的兜底填充行（模型没写断言时平台补的最低判据），是「空断言」的标记。
_MIN_LINE = re.compile(r"无报错提示")
# 自造测试数据被当成字段名（「测试角色A」输入框）：是缺陷，但性质不同——
# 这类名字本来就该是假的，改法是把输入框换成真字段，不是去真机核对。
_SELF_MADE = re.compile(r"^(?:测试|临时|示例|demo|test)", re.I)
_SELF_MADE_CODE = re.compile(r"^(?:[A-Z][A-Z0-9]{2,}[_-]|异常[-_]?\d)", re.I)
_MARKED = re.compile(r"「([^」\n]{2,60}?)（待确认：实测口径）」")
_TEXT_COLS = ("用例标题", "测试步骤", "预期结果", "备注")

# 以下分类判据全是通用形态（连接符 / 数字括号 / 通用语气词），无项目名或业务词，
# 换任何项目照常工作。core 的构件名词表(_PAGE_NOUN)、区域名、路径拆段都直接复用。
_PATH_SEP = re.compile(r"\s*(?:-|—|–|>|›|»|→|/|／)\s*")
_DYNAMIC = re.compile(r"[（(][^）)]*[）)]|\d+\s*$")
_SENTENCE = re.compile(r"^(?:我|请|未|非|该|无|当|若|如|经|系)|[，。！？；：]")
# 分类优先级：越靠前越该先看（真缺证据才值得真机补采，其余是假缺口/异类）。
_CLASSES = ("真缺证据", "路径式", "动态文案", "长句文案", "页面构件名", "区域名", "自造数据")


def _is_path(name: str) -> bool:
    # core 的 _path_parts 只认 >/→//，本地补 - 连接符（判据仍是「无 ASCII 字母数字」）。
    return bool(fact_observed._path_parts(name)) or (
        bool(_PATH_SEP.search(name)) and not re.search(r"[A-Za-z0-9]", name))


def _classify(names: list[str]) -> dict:
    """把未命中的名字按通用形态分七类（判据全项目无关，换项目照常工作）。

    分类给决策用，不是给免责用：只有「真缺证据」值得真机补采；路径式/动态
    文案/长句文案/构件名都是生成侧该改的写法（假缺口），自造数据是数据占位，
    区域名是硬错误（G17 已拦）。core 的构件名词表/区域名/路径拆段都直接复用。
    """
    buckets = {k: [] for k in _CLASSES}
    for n in names:
        name = str(n or "").strip()
        if not name:
            continue
        if _SELF_MADE.search(name) or _SELF_MADE_CODE.search(name):
            buckets["自造数据"].append(n)
        elif gate.is_region_name(name):
            buckets["区域名"].append(n)
        elif _is_path(name):
            buckets["路径式"].append(n)
        elif _DYNAMIC.search(name):
            buckets["动态文案"].append(n)
        elif _PAGE_NOUN.search(name):
            buckets["页面构件名"].append(n)
        elif _SENTENCE.search(name):
            buckets["长句文案"].append(n)
        else:
            buckets["真缺证据"].append(n)
    return buckets


def _case_classes(cases: list[dict], fixed: list[dict], name_cls: dict) -> list[str]:
    """每条未命中用例取一个主类（名字里优先级最高的那个），和 = 未命中条数。"""
    out = []
    for a, b in zip(cases, fixed):
        if not any(str(a.get(col) or "") != str(b.get(col) or "")
                   for col in _TEXT_COLS):
            continue
        ns = [n for n in dict.fromkeys(_MARKED.findall(
            " ".join(str(b.get(col) or "") for col in _TEXT_COLS))) if n in name_cls]
        out.append(next((k for k in _CLASSES if any(name_cls[n] == k for n in ns)),
                        "未分类"))
    return out


def _lines(text: str) -> list[str]:
    return [ln for ln in re.split(r"[\n；;]", str(text or "")) if ln.strip()]


def metrics(cases: list[dict], project: str = "") -> dict:
    """四项指标 + 基础计数。只读：verify 要吃副本，它会改词。"""
    total = len(cases) or 1

    pending = [c for c in cases
               if any(PENDING.search(str(c.get(col) or "")) for col in _TEXT_COLS)]

    # verify 返回改写后的新 dict（不改入参），比对新旧就知道哪几条被贴了标记。
    fixed, ob = (fact_observed.verify(cases, project) if project
                 else (cases, {"miss": 0}))
    missed = [a for a, b in zip(cases, fixed)
              if any(str(a.get(col) or "") != str(b.get(col) or "") for col in _TEXT_COLS)]
    marked = [n for b in fixed
              for n in _MARKED.findall(" ".join(str(b.get(col) or "")
                                               for col in _TEXT_COLS))]
    # 两套口径：名字级（去重，看有几种不同缺口）+ 用例级（每条未命中一个主类，
    # 和 = 未命中条数）。此前只报名字级 59 个，才被读成「189 条没分类」。
    name_buckets = _classify(list(dict.fromkeys(marked)))
    name_cls = {n: k for k, v in name_buckets.items() for n in v}
    case_cls = _case_classes(cases, fixed, name_cls)

    exp_lines = [ln for c in cases for ln in _lines(c.get("预期结果"))]
    min_lines = [ln for ln in exp_lines if _MIN_LINE.search(ln)]

    align = gate.module_alignment(cases, project)

    def _pct(n: int, d: int) -> float:
        return round(100.0 * n / (d or 1), 1)

    return {
        "cases": len(cases),
        "modules": align["total"],
        "实测未命中": {"cases": len(missed), "refs": ob.get("miss", 0),
                       "pct": _pct(len(missed), total),
                       "hint": "名字与页面实测对不上：假字段/旧叫法/自造数据",
                       "分类": {k: len(v) for k, v in name_buckets.items()},
                       "用例分类": {k: case_cls.count(k) for k in (*_CLASSES, "未分类")},
                       "待补采": name_buckets["真缺证据"][:12]},
        "待确认": {"cases": len(pending), "pct": _pct(len(pending), total),
                   "hint": "模型缺规格时铺的占位符，交付前该被追问清单接走"},
        "兜底预期": {"lines": len(min_lines), "lines_total": len(exp_lines),
                     "pct": _pct(len(min_lines), len(exp_lines)),
                     "hint": "模型没给断言、平台补的最低判据；越低越好"},
        "模块对齐": {"matched": align["matched"], "total": align["total"],
                     "plan": align["plan"], "pct": _pct(align["matched"], align["total"]),
                     "unmatched": align["unmatched"][:10]},
    }


def render(res: dict) -> str:
    """给人看的短表：一行一个指标，便于跟上一版对比。"""
    lines = [f"条数 {res['cases']} / 模块 {res['modules']}"]
    for key in ("实测未命中", "待确认", "兜底预期", "模块对齐"):
        row = res[key]
        if key == "兜底预期":
            lines.append(f"  {key}: {row['lines']}/{row['lines_total']} 行 "
                         f"= {row['pct']}%")
        elif key == "模块对齐" and not row["plan"]:
            lines.append(f"  {key}: 无生成计划，跳过")
        else:
            num = row.get("cases", row.get("matched"))
            den = row.get("total") or res["cases"]
            lines.append(f"  {key}: {row['pct']}%  ({num}/{den})")
        if key == "实测未命中" and row.get("分类"):
            by_case = row.get("用例分类") or {}
            if by_case:
                lines.append("    用例分类：" + "，".join(
                    f"{k} {v}" for k, v in by_case.items() if v))
            lines.append("    名字分类：" + "，".join(
                f"{k} {v}" for k, v in row["分类"].items() if v))
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="交付稿四项指标基线")
    ap.add_argument("path", nargs="?", help="交付稿 .xlsx")
    ap.add_argument("--project", default="", help="项目名（算实测核对与模块对齐）")
    ap.add_argument("--json", default="", help="把指标写成 json")
    ap.add_argument("-m", "--self-check", action="store_true", help="跑自检")
    args = ap.parse_args(argv)

    if args.self_check or not args.path:
        return demo()

    cases = spec_io.read_workbook(args.path)
    if not cases:
        print(f"[基线] {args.path} 里没有读到用例（表头要有「用例标题」）")
        return 2
    res = metrics(cases, args.project)
    res["source"] = os.path.abspath(args.path)
    res["project"] = args.project
    print(render(res))
    if res["模块对齐"]["unmatched"]:
        print("  对不上计划的模块：" + "、".join(res["模块对齐"]["unmatched"]))
    if res["实测未命中"]["pct"] > 10:
        print("  实测未命中偏高：先看这批名字是假字段还是真页面叫法不一致")
    out = args.json or os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "logs", "case_baseline.json")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=2)
    print(f"[基线] 写入 {out}")
    return 0


def demo() -> int:
    """自检：四条指标各造一个已知缺陷，算出来的数必须对得上。"""
    cases = [
        {"用例标题": "【正向】查询列表", "模块": "功能甲",
         "预期结果": "1、结果区显示 2 行", "测试步骤": "1、点击【查询】"},
        {"用例标题": "【异常】「异常-1」输入超长字符", "模块": "功能甲",
         "预期结果": "1、输入框截断至 20 字\n2、点击【查询】后页面无报错提示",
         "测试步骤": "1、「异常-1」输入 300 字", "备注": "【待确认】长度上限未给"},
        {"用例标题": "【正向】进入页面", "模块": "功能甲",
         "预期结果": "1、进入页面\n2、点击【查询】后页面无报错提示",
         "测试步骤": "1、进入页面\n2、点击【查询】"},
    ]
    res = metrics(cases, project="")
    assert res["cases"] == 3 and res["modules"] == 1
    assert res["待确认"]["cases"] == 1, res["待确认"]
    assert res["兜底预期"]["lines"] == 2, res["兜底预期"]
    assert res["模块对齐"]["plan"] is False        # 没项目就不判对齐
    assert res["实测未命中"]["cases"] == 0          # 没项目就不做实测核对

    # 分类口径自检：每类有样本、每名必落一类（未分类=0）。样本全用通用结构词。
    probes = {
        "真缺证据": "车宽",
        "路径式": "甲中心-乙页面",
        "动态文案": "查询结果（N 个）",
        "长句文案": "非必须项请勿填写",
        "页面构件名": "轨迹详情",
        "区域名": "筛选区",
        "自造数据": "测试角色A",
    }
    got = _classify(list(probes.values()))
    for cls, sample in probes.items():
        assert got[cls] == [sample], (cls, got)
    assert sum(len(v) for v in got.values()) == len(probes)  # 未分类=0

    # 用例级：一个名字对一类；名字缺失才落「未分类」（自检必须为 0）。
    fake_cases = [{"用例标题": "x"}]
    fake_fixed = [{"用例标题": "「车宽（待确认：实测口径）」"}]
    assert _case_classes(fake_cases, fake_fixed, {"车宽": "真缺证据"}) == ["真缺证据"]
    assert _case_classes(fake_cases, fake_fixed, {}) == ["未分类"]
    assert res["实测未命中"]["用例分类"]["未分类"] == 0
    print("case_baseline ok")
    print(render(res))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
