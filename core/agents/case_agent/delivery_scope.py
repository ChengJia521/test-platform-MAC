"""交付期「数据起始状态」作用域校正（2026-11-10）。

生成阶段可能把某个数据池无条件写进所有模块的前置，造成跨对象串台（把某类实体
的数据池写进了另一类实体的模块）。这里按项目的 `data_set_applies` 做兜底校正：

    模块名命中某数据池的适用关键词 → 保留该池口径；
    模块名不命中                    → 把「环境中已有「K」数据…」换成通用句
                                      「本用例所需数据由测试步骤现场构造…」。

零业务词：数据集名与适用关键词全部来自项目环境档案（`data_set_applies`），
通用代码只做「关键词是否出现在模块名里」的判定，换成订单号/设备号同样成立。
"""

from __future__ import annotations

import re

from core.generator import env_profile

__all__ = ["fix_dataset_scope", "fix_field_scope", "fix_entry_path",
           "drop_duplicate_id_patches"]

_GENERIC = "本用例所需数据由测试步骤现场构造，不依赖环境既有数据"
_ENTRY = re.compile(r"登录后经「([^」]{1,20})」进入")


def fix_entry_path(cases: list[dict], project: str) -> list[str]:
    """前置「入口路径」写的入口页与模块所属页面不符时校正，返回留痕。

    生成阶段常把上一个模块的入口页套到下一个模块（2026-11-10 实测：某对象模块
    里 74 条前置都写成从另一对象的查询页进入）。校正两档，都不猜词：
      ① 项目在环境档案 `entry_pages` 登记过「模块关键词 → 入口页名」→ 用登记名；
      ② 没登记/没命中 → 只有当现有入口页**不在该用例「页面菜单」里**才改写成
         「按「页面菜单」列路径进入」，避免凭空换一个平台不知道的页名。
    """
    env = env_profile.load(project)
    rules = [r for r in (env.get("entry_pages") or []) if isinstance(r, dict)]
    out: list[str] = []
    for c in cases:
        pre = str(c.get("前置条件") or "")
        m = _ENTRY.search(pre)
        if not m:
            continue
        cur, module = m.group(1).strip(), str(c.get("模块") or "")
        menu = str(c.get("页面菜单") or "")
        want = ""
        for r in rules:
            key = str(r.get("module_has") or "").strip()
            page = str(r.get("page") or "").strip()
            if key and page and key in module:
                want = page
                break
        if want and want != cur:
            pre = _ENTRY.sub(f"登录后经「{want}」进入", pre, count=1)
            out.append(f"{c.get('用例编号')} 入口路径「{cur}」→「{want}」（按项目登记）")
        elif not want and menu and cur not in menu:
            pre = _ENTRY.sub("登录后按「页面菜单」列路径进入", pre, count=1)
            out.append(f"{c.get('用例编号')} 入口路径「{cur}」不在页面菜单内 → 改引用页面菜单")
        else:
            continue
        c["前置条件"] = pre
    return out


def fix_field_scope(cases: list[dict], project: str) -> tuple[list[str], list[dict]]:
    """模块对象类型 × 字段归属护栏：内容用了别的对象类的字段 → 标记 + 登记待澄清。

    判定完全由项目配置驱动（`field_domains`）：
        {"数据集名": {"fields": [该类的字段名...], "not_in_module": [不该出现的模块关键词]}}
    命中「模块名含 not_in_module 关键词 + 内容出现 fields」即判为归属不一致。
    平台**不猜替代字段**（零编造），只留痕并入待澄清，交产品或人工定夺模块归属。
    返回 (evidence, 待澄清条目)。
    """
    env = env_profile.load(project)
    domains = env.get("field_domains") or {}
    if not isinstance(domains, dict) or not domains:
        return [], []
    ev: list[str] = []
    items: list[dict] = []
    for ds, spec in domains.items():
        if not isinstance(spec, dict):
            continue
        fields = [str(f).strip() for f in (spec.get("fields") or []) if str(f).strip()]
        excl = [str(t).strip() for t in (spec.get("not_in_module") or [])
                if str(t).strip()]
        if not fields or not excl:
            continue
        for c in cases:
            module = str(c.get("模块") or "")
            if not any(t in module for t in excl):
                continue
            text = " ".join(str(c.get(k) or "") for k in
                            ("用例标题", "前置条件", "测试步骤", "预期结果"))
            hit = [f for f in fields if f in text]
            if not hit:
                continue
            note = (f"疑模块归属错误：内容含「{'、'.join(hit)}」，"
                    f"但模块属其他对象类型，见待澄清")
            c["备注"] = (str(c.get("备注") or "") + "；" + note).strip("；")
            no = str(c.get("用例编号") or "")
            items.append({
                "question": (f"{no}「{module}」内容出现「{'、'.join(hit)}」，"
                             f"与模块对象类型不符；请确认该用例的模块归属与数据字段"),
                "ref": no})
            ev.append(f"{no} 模块/字段不符「{'、'.join(hit)}」→ 待澄清")
    return ev, items


def drop_duplicate_id_patches(cases: list[dict],
                              patches: list[dict]) -> tuple[list[dict], list[str]]:
    """编号在稿内重复时，按编号套补丁会连累多条——这些补丁先剔除并留痕。

    补丁以「用例编号」定位；编号不唯一时一条补丁命中多条会造成批量改写
    （2026-11-10 实测重复编号让一条补丁污染数十条）。返回 (保留补丁, 留痕)。
    """
    from collections import Counter
    cnt = Counter(str(c.get("用例编号") or "") for c in cases)
    kept: list[dict] = []
    ev: list[str] = []
    for p in patches or []:
        no = str(p.get("case_id") or "")
        if no and cnt.get(no, 0) > 1:
            ev.append(f"{no} 补丁跳过：编号重复 {cnt[no]} 次，先做编号唯一化")
        else:
            kept.append(p)
    return kept, ev


def fix_dataset_scope(cases: list[dict], project: str) -> list[str]:
    """把「模块不适用某数据池、却写了该池」的前置句改成通用句，返回留痕。"""
    env = env_profile.load(project)
    sets = env.get("data_sets") or {}
    applies = env.get("data_set_applies") or {}
    if not (isinstance(sets, dict) and sets
            and isinstance(applies, dict) and applies):
        return []
    out: list[str] = []
    for c in cases:
        module = str(c.get("模块") or "")
        pre = str(c.get("前置条件") or "")
        if not pre or "数据起始状态" not in pre:
            continue
        changed = False
        for k in sets:
            pat = re.compile(r"环境中已有「" + re.escape(str(k))
                             + r"」数据(?:（[^）]*）)?。?")
            if not pat.search(pre):
                continue
            tokens = [str(t).strip() for t in (applies.get(k) or [])
                      if str(t).strip()]
            if any(t in module for t in tokens):
                continue                     # 模块适用该数据池，保留
            pre = pat.sub(_GENERIC + "。", pre, count=1)
            changed = True
            out.append(f"{c.get('用例编号')} 数据起始状态「{k}」与模块不符 → 改现场构造")
        if changed:
            c["前置条件"] = pre
    return out
