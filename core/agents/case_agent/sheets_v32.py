# -*- coding: utf-8 -*-
"""V3.2 交付编排：通用覆盖矩阵 A~I / 用例评审表 / 汇总 5+3 页。

2026-11-06 按 mac 判 `fd6ceba` 的 8 项整改重做：
- 矩阵改 §4 三态打勾表（已覆盖 / 待澄清 T-xx / 不触发+依据），列具体编号，
  删掉「命中 N 条用例（命中数≠覆盖数）」这种不能交付的模糊说法；
- 评审表编号列填 §2 `{前缀}-{两位序号}`，名称列补 §4.2.1
  `{产品} > {页面/Tab} > {功能点}`，标签列留平台号双向反查；
- 页面菜单/流程/追溯三页在 sheets_v32_pages.py，§1/§7 必填页与编号注册
  在 sheets_v32_delivery.py（拆文件是 300 行红线）。

列名刻意不含「用例标题」四字，读取侧按 EXTRA_SHEETS 跳过，不污染用例统计。
"""
from __future__ import annotations

import re

from core.agents.case_agent import sheets_v32_delivery as _dv
from core.agents.case_agent import sheets_v32_pages as _pages

_style = _dv.style

# 覆盖矩阵维度（与 sheets_selfcheck.DIM_ROWS 同口径，展开成 V3.2 打勾表形态）。
# 维度 → (标题, 触发/覆盖关键词)。判定只看实际内容，不采信声明。
_MATRIX_DIMS = (
    ("A", "数据输入与校验", ("必填", "唯一", "重复", "枚举", "越界", "负数",
                          "非数字", "长度", "超长", "字符", "格式", "日期", "数值", "为空")),
    ("B", "列表与查询", ("查询", "列表", "筛选", "重置", "分页", "排序", "搜索", "默认加载")),
    ("C", "鉴权与角色", ("未登录", "登录", "权限", "角色", "会话", "越权", "鉴权")),
    ("D", "资源标识", ("详情", "查看", "编辑", "回显", "删除", "引用")),
    ("E", "时间与状态", ("启用", "停用", "有效期", "生效", "失效", "状态")),
    ("F", "重复与一致性", ("连续点击", "重复提交", "幂等", "二次提交", "重复行", "连续两次")),
    ("G", "错误与可用性", ("提示", "错误", "导入失败", "空结果", "无数据", "报错", "拦截")),
)
_NFR_KWS = ("性能", "并发", "响应时间", "sla", "吞吐", "压测")


def _blob(case: dict) -> str:
    return " ".join(str(case.get(k) or "") for k in
                    ("用例标题", "测试步骤", "预期结果", "备注")).lower()


def _hit(text: str, kws: tuple[str, ...]) -> bool:
    t = (text or "").lower()
    return any(k.lower() in t for k in kws)


def _ids_of(hits: list[dict]) -> str:
    """把命中检查点列成具体编号（§4 触发行「须有点」），不写「命中 N 条」。"""
    ids = [str(c.get("V32_ID") or c.get("用例编号") or "") for c in hits]
    ids = [x for x in ids if x]
    head = "、".join(ids[:4])
    return head + (f" 等 {len(ids)} 条" if len(ids) > 4 else "")


def _tid_of(pending: list[dict], ref: str) -> str:
    return next((str(it.get("id") or "") for it in pending
                 if str(it.get("ref") or "") == ref), "")


def prepare_pending(cases: list[dict], meta: dict,
                    pending: list[dict]) -> dict[str, str]:
    """交付页要登记的 T-xx 先入清单，自检页与清单页才能报同一个数。

    只在 V3.2 交付模式（meta.id_style=v32）生效：普通生成链路的
    `pending_out` 条数是台账契约，不能因为多出几张结构页就变。
    """
    if str((meta or {}).get("id_style") or "") != "v32":
        return {}
    mts = _dv.menu_tids(cases, pending,
                        str((meta or {}).get("project") or ""),
                        str((meta or {}).get("product") or ""))
    req = str((meta or {}).get("requirement") or "")
    for code, name, kws in _MATRIX_DIMS:
        if _hit(req, kws) and not [c for c in cases if _hit(_blob(c), kws)]:
            _dv.new_pending(
                pending,
                f"【口径】{code} {name} 维度 PRD 提及触发，本批未产出对应检查点，"
                "请确认是否忽略或补充", f"通用覆盖矩阵 {code}")
    return mts


# ---------------------------------------------------------------- ② 覆盖矩阵
def _sheet_matrix(wb, cases: list[dict], meta: dict, pending: list[dict]) -> None:
    """§4 打勾表：每行只写「已覆盖 / 待澄清 T-xx / 不触发（依据）」三态。"""
    req = str(meta.get("requirement") or "")
    rows: list[list] = []
    for code, name, kws in _MATRIX_DIMS:
        trig = _hit(req, kws)
        hits = [c for c in cases if _hit(_blob(c), kws)]
        ref = f"通用覆盖矩阵 {code}"
        if trig and hits:
            status, note = "已覆盖", "依据：本批检查点 " + _ids_of(hits)
        elif trig:
            tid = _tid_of(pending, ref)
            status = f"待澄清 {tid}" if tid else "待澄清"
            note = ("依据：触发但无检查点，已登记待澄清清单" if tid
                    else "依据：触发但无检查点，待登记待澄清清单")
        elif hits:
            status, note = "不触发", (
                f"依据：PRD 未明写该维度；本批另有 {_ids_of(hits)} 属相邻场景，"
                "不计入该维覆盖")
        else:
            status, note = "不触发", "依据：PRD 未提及相关场景，§4 矩阵模板标跳过"
        rows.append([f"{code} {name}", "是" if trig else "否", status, note])
    openapi = str(meta.get("openapi") or "").strip()
    if openapi:
        rows.append(["H 接口契约", "是", "已覆盖", f"依据：提供 OpenAPI 定义 {openapi}"])
    else:
        rows.append(["H 接口契约", "否", "不触发", "依据：未提供 OpenAPI 定义，H 维不叠加"])
    nfr = [c for c in cases if _hit(_blob(c), _NFR_KWS)]
    if nfr:
        rows.append(["I 非功能", "是", "已覆盖", "依据：本批检查点 " + _ids_of(nfr)])
    else:
        rows.append(["I 非功能", "否", "不触发", "依据：PRD 未提 SLA/性能指标，附录按需加载"])
    ws = wb.create_sheet("通用覆盖矩阵")
    cols = ("维度", "本技能是否触发", "已覆盖/待澄清", "备注")
    for r, row in enumerate(rows, 2):
        for c, v in enumerate(row, 1):
            ws.cell(r, c, v)
    _style(ws, cols, {"维度": 24, "本技能是否触发": 14,
                      "已覆盖/待澄清": 18, "备注": 66})


# ---------------------------------------------------------------- ③ 用例评审表
def _classify(case: dict) -> str:
    """按用例实际内容归类：返回 §4.2 类型枚举之一，不臆造。"""
    blob = _blob(case)
    title = str(case.get("用例标题") or "")
    note = str(case.get("备注") or "")
    if "待确认" in title or "【口径】" in note or "【待确认】" in note:
        return "pending_clarification"
    if _hit(blob, ("边界", "上限", "下限", "越界", "最多", "最少", "超长", "负数", "临界")):
        return "boundary"
    if _hit(blob, ("登录", "权限", "越权", "鉴权", "未登录", "会话")):
        return "security"
    return "functional"


def classify_v32(case: dict) -> str:
    """交付稿类型：F-xx 主流程钉 functional，标题标签优先于正文关键词。

    编号看「标题+备注」、类型看「四字段全量」是两条不同源的判定线，
    主流程预期里出现权限/边界词就会被判成 security/boundary，
    同一行里「F 码 + 非正向类型」自相矛盾。这里以标签为第一判据。
    """
    if str(case.get("V3.2码") or "").startswith("F-"):
        return "functional"
    m = re.match(r"^【(正向|边界)】", str(case.get("用例标题") or ""))
    if m:
        return "functional" if m.group(1) == "正向" else "boundary"
    return _classify(case)


def _sheet_review(wb, cases: list[dict], meta: dict,
                  menu_tids: dict[str, str]) -> None:
    """§4.2 五列；编号列填 §2 前缀号，名称列补 §4.2.1 全程路径。

    平台 `UI-xxx` 号放标签列：10 列模板执行端靠它引用；评审表用 V3.2 号，
    两套号在同一行可反查，不丢追溯。
    """
    product = str(meta.get("product") or meta.get("project") or "本项目")
    rows: list[list] = []
    for c in cases:
        vid = str(c.get("V32_ID") or c.get("用例编号") or "—")
        platform_id = str(c.get("用例编号") or "")
        title = str(c.get("用例标题") or "")
        pri = str(c.get("优先级") or "")
        menu = str(c.get("页面菜单") or "").strip()
        module = str(c.get("模块") or "").strip()
        typ = _classify(c)
        if menu:
            page = menu
        else:
            tid = menu_tids.get(module, "")
            page = f"（页面名待澄清 {tid}）" if tid else "（页面名待确认）"
        name = f"{product} > {page} > {title}"
        tags = [t for t in (platform_id, module) if t and t not in name]
        rows.append([vid, name, pri, typ, "、".join(tags) if tags else "—"])
    if not rows:
        rows = [["—", "—", "—", "—", "—"]]
    ws = wb.create_sheet("用例评审表")
    cols = ("编号", "名称", "优先级", "类型", "标签")
    for r, row in enumerate(rows, 2):
        for c, v in enumerate(row, 1):
            ws.cell(r, c, v)
    _style(ws, cols, {"编号": 12, "名称": 62, "优先级": 10,
                      "类型": 22, "标签": 26})


def build_all(wb, groups: dict, cases: list[dict], meta: dict | None = None,
              pending: list[dict] | None = None,
              menu_tids: dict[str, str] | None = None) -> dict:
    """追加 5 个结构页 + §1/§7 三个交付必填页，返回平台号 → V3.2 号映射。

    守卫：没有 project / requirement 上下文时跳过（空上下文建出来是空壳，
    且多为单测/最小调用，不该为它们付出构建成本）。
    """
    meta = meta or {}
    if not (meta.get("project") or meta.get("requirement")):
        return {}
    pend = pending if pending is not None else []
    mts = menu_tids if menu_tids is not None else {}
    ids = _dv.assign_v32_ids(cases, str(meta.get("project") or ""))
    _pages.sheet_flow(wb, meta, cases)
    _sheet_matrix(wb, cases, meta, pend)
    _sheet_review(wb, cases, meta, mts)
    _pages.sheet_trace(wb, meta, cases)
    _pages.sheet_menu(wb, cases, meta, mts)
    _dv.build_delivery(wb, cases, meta, pend, ids)
    return ids


__all__ = ["build_all", "prepare_pending", "classify_v32"]
