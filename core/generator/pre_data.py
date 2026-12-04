# -*- coding: utf-8 -*-
"""前置「数据起始状态」与用例正文的同源核对（2026-11-06，从 pre_cond 拆出）。

## 为什么要有这一层（mac 侧交接指出的自相矛盾）

交付稿 120 条里 99 条前置写「环境中已存在 键字段 = 甲值 的记录」，但当轮
正文（步骤/预期）实际用的是乙值/丙值——评审一眼看到：前置准备的
数据与正文操作的数据不是同一条。这不是文案糙，是**复现不了**：执行人按前置
准备了 A 值的数据，步骤却在查 B 值。

## 同源怎么保证（业务词不进代码）

项目在 config/precondition.json 里声明数据池的**文件、列表键、字段名、状态**：

    "data_pool": {"file": "数据池.json", "list_key": "items",
                  "field": "键字段", "status": "confirmed"}

平台据此抽出登记过的合法数据值，再回到用例正文里找「正文实际用的是哪几个值」：

    正文提到池里的值   → 数据起始状态 = 「环境中已存在 <键字段> = <那几个值> 的记录」
    正文没提池里的值   → 写「由测试步骤现场构造」——平台不知道这条用例要哪条
                         数据，就不许拿导航键冒充（见下方 2026-12-02 实测）

键字段名与值池都是**项目事实**；平台只认一条语言判据——「配置值在正文里出现
过」。换领域（订单号/交易号/设备号）零改动。
"""

from __future__ import annotations

import json
import os

__all__ = ["pool_values", "pick_used", "nav_value", "data_statement", "scope_skipped"]

# 因对象作用域不匹配而未写「环境中已存在…」的记录：(项目, 模块, 键字段)。
# 生成侧据此把降级情况统计进自检页，而不是把「待确认」塞进用例正文。
_SCOPE_SKIPPED: list[tuple[str, str, str]] = []


def scope_skipped() -> list[tuple[str, str, str]]:
    """本次进程内被作用域规则降级的前置记录（只读快照）。"""
    return list(_SCOPE_SKIPPED)


def _cfg(project: str, name: str) -> dict:
    if not project:
        return {}
    base = os.path.join("data", "projects", project, "config")
    for p in (os.path.join(base, name),
              os.path.join("data", "projects", project, name)):
        if os.path.exists(p):
            try:
                with open(p, encoding="utf-8") as f:
                    d = json.load(f)
                return d if isinstance(d, dict) else {}
            except Exception:  # noqa: BLE001  配置坏了不能挡住生成
                return {}
    return {}


def pool_values(project: str) -> list[str]:
    """项目声明的合法数据值池（config/precondition.json 的 data_pool 描述符）。

    描述符缺 file/list_key/field 时返回空——没有登记就不做同源核对，
    前置维持原样，绝不猜一个值出来。
    """
    desc = _cfg(project, "precondition.json").get("data_pool") or {}
    file = str(desc.get("file") or "").strip()
    lkey = str(desc.get("list_key") or "").strip()
    field = str(desc.get("field") or "").strip()
    want = str(desc.get("status") or "").strip()
    if not (file and lkey and field):
        return []
    rows = _cfg(project, file).get(lkey) or []
    vals: list[str] = []
    for r in (rows if isinstance(rows, list) else []):
        if isinstance(r, dict):
            if want and str(r.get("status") or "") != want:
                continue
            v = r.get(field)
        else:
            v = r if isinstance(r, str) else ""
        v = str(v or "").strip()
        if v and v not in vals:
            vals.append(v)
    return vals


def pick_used(project: str, body: str) -> list[str]:
    """正文（步骤+预期）里实际用到的池值，按出现顺序去重。"""
    s = str(body or "")
    if not s:
        return []
    return [v for v in pool_values(project) if v and v in s]


def nav_value(project: str) -> tuple[str, str]:
    """前置导航用的（键字段, 键值）——与 core/ui/nav_prelude.py 同一份配置。

    只给导航补步和数据行同源核对用；**不是**「本用例需要的起始数据」。
    """
    pre = _cfg(project, "precondition.json")
    return (str(pre.get("key_field") or "").strip(),
            str(pre.get("key_value") or pre.get("plate") or "").strip())


def statement(env: dict, project: str, body: str = "",
              module: str = "") -> str:
    """「数据起始状态」一句话。

    env_profile 的 `data_sets` 登记了数据集时优先用它；但**不能无条件取第一个**：
    数据池有对象类型（如只登记了某一类实体的数据），塞给不同对象类型的模块就是
    串台（2026-11-10 实测：甲类模块前置被写成乙类实体的数据）。

    作用域规则由项目配置 `data_set_applies` 决定（{数据集名: [适用关键词...]}）：
    - 配了 `data_set_applies` → 只有当本用例「模块名 + 正文」命中该数据集的任一
      关键词时才注入；一个都不命中就退回通用句，绝不跨对象类型硬塞。
    - 没配 `data_set_applies` → 保持旧行为（取第一个数据集），不破坏既有项目。
    代码只判「关键词是否出现在模块/正文里」，不认识任何具体业务名。
    """
    sets = env.get("data_sets") or {}
    if isinstance(sets, dict) and sets:
        applies = env.get("data_set_applies")
        if isinstance(applies, dict) and applies:
            # 按模块名判适用范围：数据池属于某类实体，模块名才是「这个模块用的是
            # 哪类数据」的稳定信号；正文里可能顺带提到别的对象名，用它判会残留串台
            # （2026-11-10 实测：正文偶含其他对象名，残留数条）。模块名缺省才退回正文。
            hay = str(module or body or "")
            for k, v in sets.items():
                tokens = [str(t).strip() for t in (applies.get(k) or [])
                          if str(t).strip()]
                keys = tokens or ([str(k).strip()] if str(k).strip() else [])
                if any(t and t in hay for t in keys):
                    note = str(v or "").strip()
                    return (f"环境中已有「{k}」数据（{note}）" if note
                            else f"环境中已有「{k}」数据")
            # 有作用域配置但本用例不命中任何数据集：退回通用句（见下）
        else:
            k, v = next(iter(sets.items()))
            return f"环境中已有「{k}」数据（{v}）" if v else f"环境中已有「{k}」数据"
    pre = _cfg(project, "precondition.json")
    key = pre.get("key_field")
    # 导航键属于某一类对象：项目配置 key_applies 声明它适用于哪些模块/正文关键词
    # （{key_applies: [词...]}）。不命中就先不写「已存在…」——2026-12-02 实测：
    # 对象不同的模块沿用另一类对象的键字段，执行人按前置备不到数据、无从复现。
    applies = [str(t).strip() for t in (pre.get("key_applies") or [])
               if str(t).strip()]
    if applies and key:
        hay = str(module or body or "")
        if not any(t in hay for t in applies):
            _SCOPE_SKIPPED.append((project, str(module or ""), key))
            return "本用例所需数据取环境中现有数据，执行前按页面实际可选项选择对象"
    used = pick_used(project, body)
    if key and used:
        # 正文用的值必须与前置准备的数据同一条（99 条前置写 A 车、正文查 B 车
        # 的教训）；键名来自项目配置，值来自正文——两边都有出处。
        return f"环境中已存在 {key} = {'、'.join(used[:5])} 的记录"
    # 正文没提到池值 → 平台不知道这条用例要哪条起始数据。导航键（key_value）只
    # 服务 Playwright 前置导航（core/ui/nav_prelude.py），拿来当数据起始状态就是误报：
    # 2026-12-02 实测某项目稿 190/336 条前置写同一车牌，其中 36 条步骤查别的车、
    # 154 条步骤压根没提车牌。宁可写「现场构造」，也不冒充「环境中已存在」。
    return "本用例所需数据由测试步骤现场构造，不依赖环境既有数据"
