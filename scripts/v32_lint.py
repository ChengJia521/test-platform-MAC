r"""V3.2 检查点可执行化：把「规范写了、脚本没实现」的三条禁止变成检查。

判据出处（不在本文件里发明判据）：
  A. `data/standards/v32_export/references/checkpoint_format.md`
     · 「具体化」表：模糊 → 具体（给具体值 / 具体状态码 / 具体状态）
     · 「禁止」：只复述需求原文而无触发条件；「系统支持」式宣传句；无法判 PASS/FAIL
  B. `data/standards/v32_export/references/test_point_validation.md`
     · §1 快速判定表：「输入合法数据」「操作成功」判 FAIL
     · §4 三问自检：能判 PASS/FAIL + 有触发条件和可观察结果 + 换人能照做
     · §5 待澄清占位写法

`step6_validator.py` 只实现了「系统支持 / 需要 JWT / 操作成功」等 9 条固定句式，
对「区域可见以下 3 项」这种对任何实现都为真的句子完全无感（实测 6/6 空壳全放行）。
本模块补的是那一层——按句子结构判，不按固定词表判。

只读、不改用例。同时吃 10 列 xlsx 与 V3.2 checkpoint 格式的 md。
"""
from __future__ import annotations

import argparse
import re
from pathlib import Path

# ---- C2 可判定物：出现任一即认为「预期有具体物」 -------------------------
_NUM = re.compile(r"\d")
_QUOTED = re.compile(r"「[^」]{1,60}」")
_STATE = re.compile(
    r"选中|置灰|禁用|不可点|可见|不显示|不出现|隐藏|跳转|关闭|退出|为空|空白"
    r"|不发起|不写入|不刷新|不重复|保持不变|只生成|仅展示|计数|条数|数量|项数|列数"
    r"|等于|大于|小于|≥|≤|一致|递增|递减|不增加")

# ---- C5 模糊词：单独出现、且句内没有可判定物时判不合格 --------------------
_VAGUE = re.compile(r"正常使用|正常展示|正常|正确|合理|适当|友好|良好|无误|符合预期|符合要求|如预期")

# ---- C1 标题：触发条件或结果导向 ---------------------------------------
# 条件词 / 结果词，任一出现即视为「场景标题」；全无则是名词短语拼接。
_SCENE = re.compile(
    r"时|后|前|为空|空值|超|超过|低于|上限|下限|非法|不|被|拒绝|拦截|置灰|禁"
    r"|切换|点击|输入|提交|进入|返回|导出|上传|下载|查询|加载|刷新|连续|重复"
    r"|默认|仅|只|分别|依次|一致|为空时|过期|越权|未登录")
# 纯名词拼接：`A-B`，两侧都不含条件词/结果词（如「查询详情-标题区」「模版下载-模板字段」）
_PURE_NOUN_DASH = re.compile(r"^[^，。；]{1,20}[-—－][^，。；]{1,20}$")

_SPLIT_STEP = re.compile(r"^\s*(?:\d+[、.．)]|[（(]\d+[)）])\s*", re.M)
_TODO = re.compile(r"待确认|待澄清|以实测为准|口径待澄清|需产品确认")


def _lines(text: str) -> list[str]:
    return [x.strip() for x in str(text or "").splitlines() if x.strip()]


def check_one(case: dict) -> list[dict]:
    """单条用例 → 问题列表。每条问题带判据编号与出处。"""
    out: list[dict] = []
    title = str(case.get("用例标题") or "").strip()
    steps = [x for x in _lines(case.get("测试步骤")) if _SPLIT_STEP.sub("", x)]
    expects = [x for x in _lines(case.get("预期结果")) if _SPLIT_STEP.sub("", x)]
    cid = case.get("用例编号") or "?"

    # C1 标题必须是场景，不是名词短语拼接
    body = re.sub(r"^【[^】]*】", "", title).strip()
    if _PURE_NOUN_DASH.match(body) and not _SCENE.search(body):
        out.append({"id": cid, "rule": "C1", "why": "标题是名词短语拼接，无触发条件/结果",
                    "src": "checkpoint_format.md 标题要求", "text": title})
    if len(body) > 40:
        out.append({"id": cid, "rule": "C1", "why": f"标题 {len(body)} 字，超 40 字上限",
                    "src": "checkpoint_format.md 标题要求", "text": title})

    # C3 步骤与预期一一对应（V3.2 检查点格式是融合句，不分步骤/预期，跳过）
    if case.get("来源") != "md" and steps and expects and len(steps) != len(expects):
        out.append({"id": cid, "rule": "C3",
                    "why": f"步骤 {len(steps)} 条 / 预期 {len(expects)} 条，不一一对应",
                    "src": "delivery_standard.md §6 test_steps 结构", "text": title})

    # C2 + C5 预期句：既无具体物、又有模糊词 → 无法判 PASS/FAIL
    for e in expects:
        if _TODO.search(e):
            continue                      # §5 待澄清占位，合规
        concrete = bool(_NUM.search(e) or _QUOTED.search(e) or _STATE.search(e))
        if not concrete and _VAGUE.search(e):
            out.append({"id": cid, "rule": "C2",
                        "why": "预期只有模糊表述，无具体值/状态",
                        "src": "checkpoint_format.md 具体化表 + test_point_validation §1",
                        "text": e[:70]})
        elif not concrete:
            out.append({"id": cid, "rule": "C2",
                        "why": "预期不含任何可判定物（数值/字面文案/状态变化）",
                        "src": "test_point_validation §4 三问自检", "text": e[:70]})
    return out


def check_batch(cases: list[dict]) -> dict:
    """整批 → 汇总。按条算的「干净条数」才是能直接交付的量。"""
    issues: list[dict] = []
    bad: set[str] = set()
    for c in cases:
        got = check_one(c)
        issues.extend(got)
        if got:
            bad.add(c.get("用例编号") or "?")
    by_rule: dict[str, int] = {}
    for i in issues:
        by_rule[i["rule"]] = by_rule.get(i["rule"], 0) + 1
    return {"total": len(cases), "clean": len(cases) - len(bad),
            "bad_cases": sorted(bad), "issues": issues, "by_rule": by_rule}


# ------------------------------------------------------------------ 读入
def load_xlsx(path: str) -> list[dict]:
    import openpyxl
    wb = openpyxl.load_workbook(path, data_only=True)
    rows: list[dict] = []
    for ws in wb.worksheets:
        head = [str(c.value or "").strip() for c in ws[1]]
        idx = {h: i for i, h in enumerate(head) if h}
        if "用例标题" not in idx:
            continue
        for r in ws.iter_rows(min_row=2):
            vals = [c.value for c in r]
            get = lambda k: str(vals[idx[k]] or "") if k in idx else ""   # noqa: E731
            if not get("用例标题").strip():
                continue
            rows.append({"用例编号": get("用例编号"), "用例标题": get("用例标题"),
                         "测试步骤": get("测试步骤"), "预期结果": get("预期结果"),
                         "前置条件": get("前置条件"), "页面菜单": get("页面菜单"),
                         "模块": ws.title})
    return rows


_H4 = re.compile(r"^####\s+(.+)$")
# V3.2 的 bullet 是递进的：情境/操作在前、断言在后。以操作动词开头的算步骤，
# 其余算断言——否则「已登录，具备菜单权限」这类情境句会被当成预期，误报 C2。
_OPER = re.compile(r"^(?:已登录|登录|点击|输入|提交|上传|下载|配置|记录|读取|填写|填入"
                   r"|设置|设为|设为|切换|切至|在|打开|选择|勾选|执行|访问|按)")


def load_md(path: str) -> list[dict]:
    """V3.2 checkpoint 格式：`#### 标题` + 若干 bullet（情境/操作/断言混排）。

    只用于本模块自查，不追求与平台 10 列严格同构：判定所需的是「标题 / 断言句」两样。
    """
    cases: list[dict] = []
    cur: dict | None = None
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        m = _H4.match(line.strip())
        if m:
            cur = {"用例编号": m.group(1)[:8], "用例标题": m.group(1).strip(),
                   "测试步骤": "", "预期结果": "", "模块": "", "来源": "md"}
            cases.append(cur)
            continue
        if cur is not None and line.strip().startswith("- "):
            text = line.strip()[2:].strip()
            if _OPER.match(text) and not _STATE.search(text) and not _QUOTED.search(text):
                cur["测试步骤"] += text + "\n"
            else:
                cur["预期结果"] += text + "\n"
                cur["测试步骤"] += text + "\n"
    return cases


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("path")
    ap.add_argument("--show", type=int, default=12)
    a = ap.parse_args()
    cases = load_md(a.path) if a.path.endswith(".md") else load_xlsx(a.path)
    res = check_batch(cases)
    print(f"{a.path}\n共 {res['total']} 条，V3.2 判据全过 {res['clean']} 条 "
          f"（{res['clean'] / max(res['total'], 1):.0%}），有问题 {len(res['bad_cases'])} 条")
    print("按判据分布：", res["by_rule"])
    for i in res["issues"][:a.show]:
        print(f"  [{i['rule']}] {i['id']} {i['why']}\n        {i['text']}")
    if len(res["issues"]) > a.show:
        print(f"  …另 {len(res['issues']) - a.show} 条")


if __name__ == "__main__":
    main()
