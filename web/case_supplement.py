"""生成完毕后的确定性收尾层（补字段矩阵、专项测试、维度追问、设计方法核对）。

从 `web/case_jobs.py` 拆出来（那个文件顶到 316 行）。这里不含任何模型调用，
只有「按需求正文抽规则 → 补用例 → 重写归档文件」这一串纯计算，与任务调度
无关；`case_jobs` 按老名字 `_supplement_matrix` 转出，调用方不用改。

2026-12-03 再拆一刀：文本收口段（事实落地/名称核对/降级回收）移进
`web/case_supplement_text.fix_text`，本文件只留「补用例 + 报数 + 落盘」。
两段之间那串判据的顺序约束仍写在原文注释里，没有改变执行顺序。
"""

from __future__ import annotations

import os

from web.case_supplement_text import fix_text
from web.job_store import _append_steps

__all__ = ["supplement_matrix"]


def supplement_matrix(jid: str, requirement: str, out: dict, kind: str,
                      meta: dict | None = None) -> dict:
    """两个确定性收尾：按 PRD 字段规格补「逐字段校验矩阵」+ 生成维度缺口追问，
    然后重写归档文件把「待澄清清单」「说明与覆盖自检」写进同一份。

    模型自报覆盖不可靠（同一批次里它可能只挑一两个字段举例），所以这层不
    经过模型：field_matrix 从需求正文抽规格再展开。维度缺口追问（A/D/S/I）
    与字段规格无关——PRD 没写权限/依赖口径时命中不到 spec，同样要问。

    meta 里的 source_doc/version 原样写进「依据文档」列（不传就是未记录）。
    """
    cases = out.get("cases") or []
    if not cases:
        return out
    from core.agents.case_agent import spec
    from core.generator import (anomaly_backfill, dim_questions, field_matrix,
                                flow_matrix, pending_confirm, rule_matrix,
                                sections, special_matrix)
    # 补全层的作用域 = **本次变更段**（与模型层同口径）。
    # 双文档输入里基线只是背景：此前补全器吃全文，等于把基线又全量补了一遍
    # （2026-11-04：基线 8 个章节也产出了用法例，覆盖虚高且评审噪音）。
    project = str((meta or {}).get("project") or "")
    # 核心流程（V3.2 Step 2「核心流程优先」）：项目配置驱动，一条端到端主流程。
    # 这条必须排在每个模块最前面——评审翻开一个 sheet 先找「主路径走通没有」，
    # 找不到就是不合格，后面字段级用例再厚也没用。
    flow_extra, flow_stat = flow_matrix.supplement(project, cases)
    if flow_extra:
        _append_steps(jid, [f"[核心流程] {flow_matrix.summary(flow_stat)}"])
    gen_text = sections.change_scope(requirement)
    # 字段/阈值补全吃**全文**（内部按 impact_sections 收作用域）：改动段常只写
    # 「改了什么」，约束仍写在基线章节的表格里，只吃变更段会一条都补不出来。
    extra, stat = field_matrix.supplement(requirement, cases + flow_extra)
    # 专项测试（安全/幂等/空态/性能）：与字段矩阵同层，但补的是「功能正确之外」
    # 的通用手法。传 cases+extra 是为了让字段名回收能用上刚补的用例，标题也一并去重。
    # 约束多写在基线章节：全文版只补已有模块的明文专项，不给基线凭空补。
    sp_extra, sp_stat = special_matrix.supplement_dual(
        requirement, gen_text, cases + extra)
    if sp_extra:
        _append_steps(jid, [f"[专项测试] 命中 {sp_stat['sections']} 段信号，"
                            f"补充 {len(sp_extra)} 条（安全/幂等/空态/性能）"])
    extra = extra + sp_extra
    # PRD 明文规则的机械落地（2026-11-06）：校验失败原因枚举、按钮跳转分支、
    # 数量上限、导出文件契约。这几类**写在需求表格里但模型看不见**——份需求列了
    # 十几条失败原因，单轮生成只会举两三个例子，剩下的全成漏测。
    # 吃**全文**（不用 gen_text）：这些规则几乎都写在基线章节的表格里，只吃变更段
    # 等于一条都抽不到；它们本身是「需求写死的硬事实」，补进来不构成虚高。
    rl_extra, rl_stat = rule_matrix.supplement(requirement, cases + extra)
    if rl_extra:
        _append_steps(jid, [f"[明文规则] 命中 {rl_stat['sections']} 段，补充 "
                            f"{len(rl_extra)} 条（校验失败原因/按钮分支/数量上限/"
                            "导出文件契约）"])
    extra = extra + rl_extra
    # PRD 明文规则第二组（2026-11-06，mac 对照稿指出的 5 条真缺口）：位数边界/
    # 大小写/留空合法/异步完成提示/保留期——句式与 rule_matrix 四类零重叠
    # （field_spec 不认「N位/M位号」，limit 只认数量单位，branch 只认按钮）。
    # 与 rule_matrix 同口径：吃全文、按章节配模块、同模块标题去重。
    from core.generator import rule_matrix_more
    rx_extra, rx_stat = rule_matrix_more.supplement(requirement, cases + extra)
    if rx_extra:
        _append_steps(jid, [f"[明文规则二] 命中 {rx_stat['sections']} 段，补充 "
                            f"{len(rx_extra)} 条（位数边界/大小写/留空合法/"
                            "完成提示/保留期）"])
    extra = extra + rx_extra
    # 通用异常兜底：模块【异常】=0 才注入通用异常用例（与 special_matrix 维度不重叠）。
    ab_extra, ab_stat = anomaly_backfill.supplement(requirement, cases + extra)
    if ab_extra:
        _append_steps(jid, [f"[异常兜底] 补 {len(ab_extra)} 条通用异常用例（{ab_stat['modules_filled']} 模块）"])
    extra = extra + ab_extra
    # 事实落地闸（2026-11-03）：补充层的动作控件须有需求/快照实据，查无则改写「待澄清」，模型层天然有据不过闸。
    if extra:
        from core.generator import fact_guard
        from core.generator.action_plan import action_plan
        from core.generator.field_matrix import _scope_sections
        project = str((meta or {}).get("project") or "")
        # 豁免集合：action_plan 按原文推导的动作名有依据，不当作幽灵控件。
        allowed = [action_plan(body)["action"]
                   for _t, body in _scope_sections(requirement)]
        extra, fg_stat = fact_guard.apply(extra, requirement, project,
                                           allowed=allowed)
        if fg_stat["rewritten"]:
            _append_steps(jid, [f"[事实落地闸] {fg_stat['rewritten']} 条补充用例的"
                                f"动作控件在需求/快照里查无实据，已改写为待澄清："
                                + "、".join(f"{k}×{v}"
                                           for k, v in fg_stat["ghosts"].items())])
    merged = flow_extra + cases + extra
    # 补层账本（2026-12-03 评审第 1 条）：这些层直接读写同一个 cases 列表，后面的层
    # 看到的是前面改过的数据。这里只做「看得见」的最小改造——每层贡献几个条 + 一行
    # 日志，外加「模型原稿一条不少」的断言。声明式管道与「从第 k 层重跑」不做：
    # 前面的层会改写标题/模块，从中间层起跑拿不到同样的输入（见评审结论）。
    _orig_titles = {str(c.get("用例标题") or "") for c in cases}
    _lost = _orig_titles - {str(c.get("用例标题") or "") for c in merged}
    if _lost:
        _append_steps(jid, [f"[补层账本] 告警：{len(_lost)} 条模型原稿用例在补层后不见了"
                            + "（" + "、".join(sorted(_lost)[:5]) + "）"])
    _n_field = (len(extra) - len(sp_extra) - len(rl_extra) - len(rx_extra)
                - len(ab_extra))
    _append_steps(jid, ["[补层账本] " + " ".join(
        f"{_k}+{_v}" for _k, _v in (("核心流程", len(flow_extra)), ("字段/场景", _n_field),
                                    ("专项", len(sp_extra)), ("明文规则", len(rl_extra)),
                                    ("明文规则二", len(rx_extra)),
                                    ("异常兜底", len(ab_extra))))
        + f" → 合并 {len(merged)} 条（模型原稿 {len(cases)}）"])
    # 文本收口三段（事实层 → 名称层 → 形态层）与各步顺序判据都在
    # case_supplement_text 里；这里只拿回结果和统计。
    merged, txt = fix_text(jid, merged, requirement, project, out)
    if extra:
        out["cases"], out["count"] = merged, len(merged)
        # 三类补充分开报数：字段规格 / 专项手法 / 功能点呈现。混成一个数字后
        # 覆盖涨了也说不出是哪一层涨的，调参就只能靠猜。
        n_scene = int(stat.get("scene_added") or 0)
        n_field = len(extra) - len(sp_extra) - n_scene
        _append_steps(jid, [f"[确定性补全] 作用域 {stat.get('scope', 0)} 段，"
                            f"命中 {stat['specs']} 条字段规格 → "
                            f"补 {n_field} 条；专项测试补 {len(sp_extra)} 条；"
                            f"功能点呈现补 {n_scene} 条"])
        for _line in stat.get("trio_notes") or []:
            _append_steps(jid, [f"[{_line}]"])
        for _line in stat.get("scene_notes") or []:
            _append_steps(jid, [f"[{_line}]"])
    # A/D/S/I 缺的是 PRD 口径不是用例：转成「已向产品提出的问题」进待澄清清单。
    # 真正的追加在 write_workbook 里统一做（审核保存/导出也要有）；这里只打日志，
    # 不为它单独触发一次重写——首次落盘时已经写进去了，再写一遍是纯冗余 IO。
    asks = dim_questions.collect(spec.group_by_module(merged), requirement)
    if asks:
        _append_steps(jid, [f"[维度缺口] {dim_questions.summary(asks)}"])
    # 设计方法核对（决策表/状态转换）：只提示不阻断——自然语言判「某条件测到没有」有误报空间。
    try:
        from core.generator import method_check as _mc
        _m = _mc.analyze(requirement, merged)
        _append_steps(jid, [f"[设计方法] {_m['summary']}"] + _mc.gate_lines(_m, 5))
    except Exception as e:  # noqa: BLE001  核对失败不影响已生成结果
        _append_steps(jid, [f"[设计方法] 核对失败：{type(e).__name__}: {e}"])
    if (not extra and not flow_extra and not txt["ff"]["filled"]
            and not txt["mg"]["renamed"]
            and not txt["es"]["filled"] and not txt["ur"]["demoted"]
            and not txt["mm"]["cleared"] and not txt["mm"]["replaced"]
            and not txt["pk"]["parked"] and not txt["ec"]["stripped"]):
        return out
    if (flow_extra or txt["mg"]["renamed"] or txt["es"]["filled"]
            or txt["ur"]["demoted"]
            or txt["mm"]["cleared"] or txt["mm"]["replaced"] or txt["pk"]["parked"]
            or txt["ec"]["stripped"]):
        # 只改了模块名/主语/降级描述时也要把结果带回任务产物，否则内存里是新的、
        # 调用方拿到的还是旧的（下次审核保存又会写回旧文本）。
        out["cases"], out["count"] = merged, len(merged)
    path = out.get("file") or ""
    if not path or not os.path.exists(path):
        return out
    try:
        # 缺文案/缺边界/缺类型检测项并进「待澄清清单」（annotate=False：只出清单，
        # 不改预期，免得把已有的硬断言成批降级成 TODO）。
        # known：探针实测过的文案。引号里的话只要在库里就不是「缺文案」——
        # 真机 2026-11-04：UI-008 的「请输入5-10000内的正整数」本就是实测原文，
        # 却因 PRD 没写被报成缺口，清单里多出一条产品无法回答的「问题」。
        # 判据输入必须是**完整需求原文**：requirement 在双文档/分批模式下只是
        # 切给模型的片段，拿它当出处会把基线里写明的阈值判成「PRD 未定义」。
        # 补全用例仍用片段（作用域=变更段），这里只换核对口径。
        from core.generator import page_texts as _pt
        from core.agents.case_agent.tools_meta import fact_text as _fact_text
        found = pending_confirm.scan(
            merged, _fact_text(requirement), annotate=False,
            known=_pt.known_texts(str((meta or {}).get("project") or "")))
        # question 必须是**一句能直接问产品的话**：`expect` 现在存的是真正缺的那
        # 段（引号原文 / 按类型生成的缺口句），不再是整段预期结果——后者会把用例
        # 正文抄进提问栏（2026-11-03 实测 T-11~T-15 五条全是这个毛病）。
        items = [{"question": f"{it['kind']}：{it['expect']}",
                  "ref": it["title"]} for it in found.get("items") or []]
        # 条数配额（生成侧硬上限，见 core/generator/quota）：分批生成按小标题切块，
        # 一个功能被切成十块就会写出十倍条数——这里在落盘前按模块压回上限，
        # 主流程优先保留，被裁的进日志（不做静默丢弃）。数值按项目覆盖。
        from core.generator import quota
        _units = int((meta or {}).get("units") or 1)
        merged, q_stat = quota.trim(
            merged, quota.per_unit(str((meta or {}).get("project") or "")) * max(1, _units),
            units=_units)
        if q_stat["dropped"]:
            _append_steps(jid, [f"[条数配额] {quota.summary(q_stat)}"])
        # 确定性质量闭环（quality_close）：补 I 清理说明、J/E 缺的异常与边界。
        # 放在配额裁剪**之后**——缺口修复用例是覆盖面兜底，不能被配额当普通
        # 用例裁掉（P0-1 的教训）；close 本身幂等（模块已有该类用例就不再补）。
        from core.generator import quality_close
        merged, qc_stat = quality_close.close(merged, requirement)
        if qc_stat["anomaly_added"] or qc_stat["boundary_added"] or qc_stat["cleanup_fixed"]:
            _append_steps(jid, [f"[质量闭环] 补清理 {qc_stat['cleanup_fixed']}、"
                                f"异常 {qc_stat['anomaly_added']}、边界 {qc_stat['boundary_added']}"])
        # 输入格式闸（2026-12-09）：位数没依据的边界用例不进交付表——"该字段定长
        # N 位"或"长度由规则决定"的字段，模型按默认最多 20 字切出来的边界执行人
        # 照着做只会得到"需求没规定"，评审也判不了对错。删掉的理由进追问台账，
        # 让产品把规则补上（补上后按 rule_matrix 的位数边界重出）。
        from core.generator import boundary_format
        merged, bf_removed = boundary_format.drop_unsupported(merged)
        if bf_removed:
            _append_steps(jid, [f"[输入格式闸] {len(bf_removed)} 条边界用例的位数无依据"
                                f"（字段有定长规则或长度由规则决定），未写入交付表："
                                + "、".join(f"{r['title'][:16]}（{r['why']}）"
                                           for r in bf_removed[:4])])
            try:
                from web import question_store
                question_store.register(str((meta or {}).get("project") or ""), [
                    {"question": f"{r['why']}。请补充该字段的格式规则（位数/字符集/校验规则），"
                                 f"补上后按规则重出边界用例。", "ref": r["title"]}
                    for r in bf_removed], src="输入格式闸")
            except Exception:  # noqa: BLE001  台账失败不影响交付
                pass
        out["cases"], out["count"] = merged, len(merged)
        merged_meta = dict(meta or {})
        # 这里会整本重写交付 sheet：检索状态必须一起带过来，否则文档信息页
        # 从「命中 N 篇」被覆盖回「未执行」（2026-12-14 评审 C）。
        # 分母/台账/检索状态必须继承前置写盘时的口径：以前只带 pending，
        # 于是补全矩阵一重写，分母就从「本次章节」退回「整份需求」，
        # 15 vs 16 两套数打架（2026-12-14 评审返工 2）。
        for _k in ("scope_keys", "requirement", "chapters"):
            if not merged_meta.get(_k) and (meta or {}).get(_k):
                merged_meta[_k] = (meta or {})[_k]
        if not merged_meta.get("rag"):
            from core.agents.case_agent import tools_meta as _tm
            merged_meta["rag"] = _tm.rag_status(
                str(merged_meta.get("project") or ""),
                str(merged_meta.get("requirement") or ""))
        merged_meta["pending_items"] = items
        merged_meta["requirement"] = requirement   # 让追问措辞能点到具体缺口
        merged_meta["chapters"] = "、".join(stat.get("chapters") or [])
        spec.write_workbook(merged, path, kind, meta=merged_meta)
        # pending 数据带出（2026-11-04）：待澄清清单不再随用例文件输出，
        # 调用方（job 产物消费方/测试）从 res["pending"] 拿追问全集。
        out["pending"] = merged_meta.get("pending_out") or []
    except Exception as e:  # noqa: BLE001  落盘失败不影响已生成结果
        _append_steps(jid, [f"[字段校验矩阵] 重写归档文件失败：{e}（原文件保留）"])
    return out
