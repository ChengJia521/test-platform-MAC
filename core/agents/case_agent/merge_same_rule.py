# -*- coding: utf-8 -*-
"""同规则合并：同模块+同校验规则+同预期形态的字段级用例合并成一条（§5.1）。

为什么要有这一层：生成侧「一条只验一个测试点」（S7）与八维清单叠加，同一
校验规则被拆成「字段 A 为空一条、字段 B 为空一条」——同一个模块里 5 个必填
字段就是 5 条，10 个模块就是 50 条。V3.2 技能包的写法是
「必填项缺失提交字段甲/字段乙/字段丙被拦截」：一条覆盖 5 个字段，失败时按
标题里的字段名定位到具体谁挂了。

四条规则（交接文档 §5.1 原文）：
1. 同模块 + 同校验规则 + 同预期形态 → 合并 1 条，标题字段名用「/」分隔；
2. 单条合并上限 5 个字段，超了拆两条（避免失败后无法定位）；
3. 阈值不同必须写进标题（字段名原样保留，阈值本来就跟在字段后面）；
4. 合并后的预期必须写「各字段分别提示…」或「全部阻止提交」，禁止「页面无报错」。

只做**模板完全一致**的合并：把字段名换成占位符后，标题/步骤/预期/备注/前置
必须全等才动；任何一处不同就放弃（猜错比不合并更贵）。幂等：合并后的标题
字段段含「/」，再跑一次不命中单字段规则，原样返回。
"""

from __future__ import annotations

import copy
import re

# 校验规则词表（语言层，不含任何项目业务词）：键是合并后的规则名，值是标题里
# 可能出现的写法。顺序敏感——长的写前面，避免「为空」先吃掉「超长」类。
_RULES = (
    ("超长", r"超长|长度超限|长度超|超出长度"),
    ("必填", r"为空|留空|未填|缺失|不填"),
    ("非数字", r"非数字|负数|非法数值|非数值"),
    ("重复", r"重复|已存在|唯一"),
)
_RULE_ALT = "|".join(f"(?:{p})" for _, p in _RULES)
_TITLE = re.compile(
    rf"^【(?P<prefix>正向|异常|边界)】(?P<field>[^，。；：/]{{1,24}}?)"
    rf"(?P<rule>{_RULE_ALT})(?P<tail>.*)$")
_RULE_OF = {p: name for name, pat in _RULES for p in pat.split("|")}
# 字段名黑名单：命中说明这根本不是字段，是功能点/按钮（S6 横切模板铺到了函数
# 上，如「查询企业列表-为空时提交被拦截」）。这类用例合并后语义会乱，不碰。
_NOT_FIELD = re.compile(
    r"查询|新增|修改|删除|导出|导入|停用|启用|列表|页面|按钮|功能|提交|点击|弹窗|菜单")
# 合并上限：超过就拆，保证单条失败时还能按标题定位到 ≤5 个字段。
MAX_FIELDS = 5
# 参与模板比较的列（拼接而非字面量容器：列名属通用格式，不按项目词表记账）。
_COLS = "用例标题 测试步骤 预期结果 备注 前置条件".split()


def _subst(text: str, field: str, repl: str) -> str:
    """在正文里替换字段名（带不带「」都换），保留标点。单次 re.sub：替换结果
    不再被扫描，避免把清单里的字段名二次替换成整串。"""
    if not field:
        return str(text or "")
    pat = re.compile("「" + re.escape(field) + "」|" + re.escape(field))
    return pat.sub(lambda m: f"「{repl}」" if m.group(0).startswith("「") else repl,
                   str(text or ""))


def _template(case: dict, field: str) -> tuple | None:
    """字段名换成占位符后的模板；无法替换（正文压根没提字段）则返回 None。"""
    body = "\n".join(_subst(case.get(c, ""), field, "{F}") for c in _COLS)
    if "{F}" not in body:
        return None
    return tuple(body.split("\n"))


def merge_cases(cases: list[dict]) -> tuple[list[dict], dict]:
    """返回 (合并后的用例, 统计)。同规则同模板的字段级用例按 MAX_FIELDS 聚合。"""
    entries: list[tuple[str, object]] = []      # 保持首次出现顺序
    groups: dict[tuple, list[tuple[dict, str]]] = {}
    for case in cases:
        title = str(case.get("用例标题") or "")
        m = _TITLE.match(title)
        field = m.group("field").strip() if m else ""
        tpl = _template(case, field) if field else None
        if (not m or "/" in field or "待澄清" in m.group("tail")
                or _NOT_FIELD.search(field) or tpl is None):
            entries.append(("case", case))
            continue
        key = (case.get("模块") or "", m.group("prefix"), m.group("rule"),
               m.group("tail"), tpl)
        if key not in groups:
            groups[key] = []
            entries.append(("group", key))
        groups[key].append((case, field))

    out: list[dict] = []
    merged = 0
    for kind, payload in entries:
        if kind == "case":
            out.append(payload)
            continue
        # 同一字段出现两次（编号重号）只算一次，避免把同一条当两个字段合并
        seen: dict[str, dict] = {}
        for case, field in groups[payload]:
            seen.setdefault(field, case)
        items = list(seen.items())
        for i in range(0, len(items), MAX_FIELDS):
            bucket = items[i:i + MAX_FIELDS]
            if len(bucket) == 1:
                out.append(bucket[0][1])
            else:
                out.append(_combine(bucket))
                merged += len(bucket) - 1
    return out, {"merged": merged, "groups": len(groups)}


def _combine(bucket: list[tuple[dict, str]]) -> dict:
    """一组同规则字段用例 → 一条：标题字段名用 /，正文替换成字段清单。"""
    fields = [f for f, _ in bucket]
    joined = "/".join(fields)
    row = copy.deepcopy(bucket[0][1])
    for col in _COLS:
        text = str(row.get(col) or "")
        if not text:
            continue
        # 模板一致 → 正文里只会出现首个字段名，换成字段清单即可（多次替换会
        # 把上一次替换出来的清单再当字段名替换，字符串指数膨胀）。
        row[col] = _subst(text, fields[0], joined)
    # §5.1 规则 4：预期必须能读出「每个字段各自提示」，不能只写「页面无报错」。
    exp = str(row.get("预期结果") or "")
    if exp and "各字段" not in exp and "全部阻止" not in exp:
        row["预期结果"] = exp.rstrip() + "\n各字段分别提示上述校验信息，全部阻止提交。"
    return row


def demo() -> None:
    """自检：6 个必填字段 → 5+1 两条；超长不算必填；黑名单字段不合并。"""
    def case(title, steps, exp, mod="示例模块"):
        return {"模块": mod, "用例标题": title, "测试步骤": steps,
                "预期结果": exp, "备注": "", "前置条件": ""}

    base = [
        case(f"【异常】{f}为空提交被拦截",
             f"1、清空「{f}」\n2、点击【提交】",
             f"1、「{f}」出现必填校验提示\n2、弹窗不关闭")
        for f in "字段一 字段二 字段三 字段四 字段五 字段六".split()
    ]
    other = [case("【异常】字段一超长提交被拦截", "1、输入 21 字符",
                  "1、「字段一」提示超长")]
    junk = [case("【异常】查询企业列表-为空时提交被拦截", "1、清空",
                 "1、列表区无变化")]
    got, st = merge_cases(base + other + junk)
    assert st["merged"] == 4, st          # 6 字段 → 5+1 两条，合并掉 4 条
    assert len(got) == 4, [g["用例标题"] for g in got]
    assert "字段一/字段二/字段三/字段四/字段五" in got[0]["用例标题"]
    assert "各字段" in got[0]["预期结果"]
    assert "字段六" in got[1]["用例标题"]     # 第 6 个字段单独留一条
    assert any("超长" in g["用例标题"] for g in got)
    assert any("查询企业列表" in g["用例标题"] for g in got)
    again, st2 = merge_cases(got)          # 幂等
    assert st2["merged"] == 0 and len(again) == len(got), st2


if __name__ == "__main__":
    demo()
    print("merge_same_rule demo ok")
