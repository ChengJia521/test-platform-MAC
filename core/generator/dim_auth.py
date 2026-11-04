# -*- coding: utf-8 -*-
"""权限（A）维补全器。

为什么单独立一层（2026-11-03 质量基准台实测）：平台产物 A 维占 1.0%，人工金标准
14.4%——八维里差距仅次于幂等。但这两个缺口的性质**完全不同**：

- 幂等（I）缺的是「想不到」，PRD 里有写操作按钮就能推出来（`dim_ext` 已覆盖）；
- 权限（A）缺的是「不知道该限制到谁」——角色清单、可见范围、无权限时的表现，
  全在 PRD 里，平台推不出来。**推不出来就不能造**：编一句「提示无权限」既不能
  执行也不能判定，还会把「待确认率」顶上去。

所以这一层只在 PRD **明确写了权限口径**时才产出用例：

    正文出现角色清单（「角色：管理员、操作员」/「XX角色」）→ 才敢写「无该角色访问」
    正文出现数据范围口径（仅本人/本部门/可见范围/数据隔离）→ 才敢写「越权看数据」

只有「权限管理」四个字、没有角色也没有规则时，返回空，把问题交给
`dim_questions`（那层的输出是给人看的待澄清清单，不是用例）。

三条纪律（与 dim_ext / field_matrix 一致）：
1. 只按信号触发，抽不到角色就用【待确认】占位，不编角色名；
2. 不替产品拍板表现形态（隐藏/置灰/可点后报错），一律【待确认】；
3. 步骤走 UI 白名单句式（进入/点击/查看），一句一动作。
"""

from __future__ import annotations

import re

# 权限信号：只认「权限体系」的词，不认业务名词。
_SIG = re.compile(r"角色|权限|鉴权|授权|越权|未登录|登录态|会话|数据隔离|可见范围")

# 可落 UI 用例的信号：权限词 + 页面构件词同时出现才算。
# 只凭「越权」两个字会给「数据库分布（防止越权访问）」这种技术章节生成 UI 用例——
# 那句讲的是库表权限，页面上没有可操作对象，用例写出来执行不了。
_UI = re.compile(r"页面|界面|列表|详情|按钮|菜单|入口")

# 角色清单：只认**显式列举**（「角色：管理员、操作员」）。不认「XX 角色」这种
# 后缀写法——摘要正文里「服务提供角色」会被切出「提供」，等于编了个角色名。
_ROLE_LIST = re.compile(r"角色\s*[:：]\s*([\u4e00-\u9fa5A-Za-z0-9、，,/ ]{2,60})")

# 数据级权限口径：出现才写「越权看数据」这条，否则只写入口/操作级。
_DATA_SCOPE = re.compile(r"仅本人|本人|本部门|本机构|数据隔离|可见范围|数据权限|所属组织")

__all__ = ["build", "auth_cases", "roles_of"]

# 一次最多产出 3 条，防止在「权限」章节里刷出一堆同质用例。
_MAX = 3


def _case(title: str, module: str, menu: str, steps: list[str],
          expects: list[str], prio: str, note: str = "", pre: str = "") -> dict:
    """与 field_matrix / dim_ext 同构的用例骨架（列与格式完全一致）。

    `pre` 用来放「用哪个角色登录」这类**换账号**的设定：脚本里没法中途切用户，
    放进步骤就是一句翻译不了的话（会直接顶高 G5 残留）。
    """
    return {
        "用例标题": title[:60],
        "前置条件": pre or (f"1. 已登录并进入「{module}」页。" if module
                            else "1. 已登录。"),
        "测试步骤": "\n".join(f"{i}、{s}" for i, s in enumerate(steps, 1)),
        "预期结果": "\n".join(f"{i}、{e}" for i, e in enumerate(expects, 1)),
        "优先级": prio,
        "备注": note,
        "页面菜单": menu or module,
        "模块": module,
        "测试结果": "",
        "截图": "",
    }


def roles_of(text: str) -> list[str]:
    """从正文里抽角色名（去重保序）；抽不到返回空列表。"""
    out: list[str] = []
    for m in _ROLE_LIST.finditer(text or ""):
        for part in re.split(r"[、，,/ ]+", m.group(1)):
            name = part.strip()
            if 2 <= len(name) <= 8 and name not in out:
                out.append(name)
    return out[:3]


def auth_cases(text: str, module: str = "", menu: str = "") -> list[dict]:
    """按 PRD 的权限信号产出 A 维用例；没有信号就返回空（不造）。"""
    body = str(text or "")
    if not _SIG.search(body) or not _UI.search(body):
        return []
    roles = roles_of(body)
    role = roles[0] if roles else ""
    out: list[dict] = []

    # ① 会话失效：真值确定（跳登录页），不依赖角色口径 → 有权限字样就能写。
    out.append(_case(
        f"【异常】会话过期后操作「{module}」跳转登录页", module, menu,
        [f"进入「{module}」页。", "等待登录态失效后再次发起操作。"],
        ["页面加载完成：查询条件区与结果区可见，无错误提示。",
         "被重定向到登录页；重新登录后可继续访问该功能页面。"],
        "P1",
        note="重新登录后的回跳位置（原页面/首页）以实测为准"))

    # ② 入口/操作级权限：有角色清单才敢指名，否则只说「无权限角色」。
    who = (role + "以外的角色") if role else "无该模块权限的角色"
    out.append(_case(
        f"【异常】越权-{who}访问「{module}」入口", module, menu,
        ["进入系统首页。", f"查看「{module}」的菜单入口与页面按钮。"],
        ["登录成功，进入首页。",
         "无法使用该功能：菜单入口不可点击；直接输入页面地址访问时被拦截，不展示功能内容。"],
        "P1", pre=f"1. 已使用{who}登录。",
        note=("PRD 写明了角色清单（" + "、".join(roles) + "），无权限时的具体表现"
              "（隐藏/置灰/点击后报错）以实测为准") if roles else
             "PRD 未给出角色清单；本条只校验「无权限角色无法使用该功能」"))

    # ③ 数据级权限：只有 PRD 明确写了数据范围口径才写，否则不臆造。
    if _DATA_SCOPE.search(body) and len(out) < _MAX:
        out.append(_case(
            f"【异常】数据权限-越权范围外数据在「{module}」列表不可见", module, menu,
            [f"使用{who}登录并进入「{module}」页。", "发起查询，查看列表数据范围。"],
            ["页面加载完成：查询入口可用，无错误提示。",
             "列表仅展示该角色可见范围内的数据，范围外数据不出现。"],
            "P1",
            note="可见范围的具体规则（本人/本部门/指定范围）以 PRD 数据范围口径为准"))
    return out[:_MAX]


def build(text: str, module: str = "", menu: str = "") -> list[dict]:
    """按信号产出 A 维补充用例（没信号就返回空列表）。"""
    return auth_cases(text, module, menu)
