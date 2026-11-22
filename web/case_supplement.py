"""生成完毕后的确定性收尾层（补字段矩阵、专项测试、维度追问、设计方法核对）。

从 `web/case_jobs.py` 拆出来（那个文件顶到 316 行）。这里不含任何模型调用，
只有「按需求正文抽规则 → 补用例 → 重写归档文件」这一串纯计算，与任务调度
无关；`case_jobs` 按老名字 `_supplement_matrix` 转出，调用方不用改。
"""

from __future__ import annotations

import os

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
    # 「页面实测文案」收口（2026-11-03）：确定性层按 PRD 规格产出的空值/非法/越界用例，
    # PRD 不写提示语预期带【待确认】；探针采到实测文案则按「场景↔触发条件」填回，填不上留产品。
    from core.generator import fact_fill
    merged, ff_stat = fact_fill.apply(merged, str((meta or {}).get("project") or ""))
    # 补不上的文案占位不能留在**预期**里：那句就变成「执行人不知道看什么」。
    # 降级成「以实测为准」，句子仍要求「出现提示/发生跳转」，可判定性反而成立。
    merged, dm_stat = fact_fill.demote(merged)
    if dm_stat["demoted"]:
        _append_steps(jid, [f"[文案占位降级] {dm_stat['demoted']} 条预期的"
                            "【待确认】文案改为「以实测为准」，文案进备注："
                            + "、".join(dm_stat["details"][:5])])
    # 「页面提示「X」」里的 X 若只是输入框 placeholder，这句在真机上必红（placeholder
    # 不进正文文本）。**必须排在 `drop_ungrounded` 之前**：后者见文案在证据库里就
    # 放行，而 placeholder 恰恰在库里，那句"提示"会一路活到交付物里（2026-11-06）。
    merged, ph_stat = fact_fill.fix_placeholder_prompt(
        merged, str((meta or {}).get("project") or ""))
    if ph_stat["rewritten"] or ph_stat["removed"]:
        _append_steps(jid, [f"[占位提示纠正] {ph_stat['rewritten'] + ph_stat['removed']} 处"
                            "「页面提示「X」」实为输入框占位提示（placeholder 不进正文，"
                            "断言必假失败），已改写为「占位提示显示」或删除重复分句："
                            + "、".join(ph_stat["details"][:5])])
    # 「（文案以实测为准）」里的值位，其实在配对步骤里就有：上传的模板文件名、
    # 输入框里填的取值。借回来就多一句能跑的 to_contain_text；不借执行人只能猜
    # （模型实测写了 6 次「已上传文件名（文案以实测为准）」）。
    if merged:
        from core.generator import expect_value
        merged, ev_stat = expect_value.fill(merged)
        if ev_stat["filled"]:
            _append_steps(jid, [f"[取值回填] {expect_value.summary(ev_stat)}："
                                + "、".join(ev_stat["details"][:5])])
    else:
        ev_stat = {"filled": 0}
    # 查无出处的提示文案（模型写得很像真的，需求与实测库里都没有）：这类比
    # 【待确认】更危险——长得像断言，评审不怀疑，真机跑起来才发现页面没这句。
    merged, ug_stat = fact_fill.drop_ungrounded(
        merged, requirement, str((meta or {}).get("project") or ""))
    if ug_stat["dropped"]:
        _append_steps(jid, [f"[可溯源] {ug_stat['dropped']} 条预期里的提示文案在需求原文"
                            "与实测文案里都查不到，已改为「文案以实测为准」："
                            + "、".join(ug_stat["details"][:5])])
    if ff_stat["filled"]:
        out["cases"] = merged
        _append_steps(jid, [f"[实测文案] {ff_stat['filled']} 条预期由【待确认】改为"
                            f"页面实测原文：" + "；".join(ff_stat["details"][:5])])
    # 模块名出处核对（2026-11-05 真机 77 条）：sheet 名就是评审执行时的入口页面，
    # 模型常把原文两个片段拼成一个**不存在**的页面名（实测 77/77 落在一个 PRD 里
    # 0 次出现的串上），而同一批用例的「页面菜单」列写的是真有出处的名字。
    # 放在文本定稿之后、写盘之前：改名要连步骤里的「进入「旧名」」一起换。
    mg_stat = {"renamed": 0, "unresolved": []}     # 空批次也要有值，下面几处直接取键
    mm_stat = {"checked": 0, "kept": 0, "cleared": 0, "replaced": 0, "details": []}
    if merged:
        from core.generator import module_grounded
        merged, mg_stat = module_grounded.reconcile(
            merged, requirement, str((meta or {}).get("project") or ""))
        if mg_stat["renamed"] or mg_stat["unresolved"]:
            _append_steps(jid, [f"[模块名核对] {module_grounded.summary(mg_stat)}"])
        # 「页面菜单」列核对：这一列是**操作指令**，执行人照着它点菜单。写了原文与
        # 快照都查不到的路径，第一步就停住；`pre_cond` 还会把它抄进前置条件，
        # 一条假名扩散成两条。清空比留假名好——pre_cond 见空会写「菜单名以实测为准」。
        merged, mm_stat = module_grounded.reconcile_menu(
            merged, requirement, str((meta or {}).get("project") or ""))
        if mm_stat["cleared"] or mm_stat["replaced"]:
            _append_steps(jid, [
                f"[菜单名核对] 「页面菜单」列核对 {mm_stat['checked']} 条："
                f"{mm_stat['kept']} 条有出处，{mm_stat['replaced']} 条改用模块名，"
                f"{mm_stat['cleared']} 条查不到出处已清空并写备注（"
                + "、".join(mm_stat["details"][:4]) + "）"])
        # 未决的模块名已经写进用例备注了，但备注不会有人主动翻：同时落一条追问，
        # 让产品在追问文档里直接答「这页在哪个菜单下」。不落库的话，这批复用名会
        # 一直留在交付物里，而门禁和真机都不会因为它变红（2026-11-05 实测）。
        if mg_stat["unresolved"]:
            try:
                import web.question_store as question_store
                question_store.register(
                    str((meta or {}).get("project") or ""),
                    [{"question": f"模块「{m}」在需求原文与实测快照中都查不到对应页面，"
                                  "请确认它属于哪个菜单页（决定用例归属的 sheet 名）。",
                      "ref": m} for m in mg_stat["unresolved"]],
                    src="模块名核对")
            except Exception as e:      # noqa: BLE001  台账坏了不能拖垮生成
                _append_steps(jid, [f"[模块名核对] 追问台账写入失败：{type(e).__name__}: {e}"])
    # 最后一道（2026-11-06）：预期里仍查无出处的引号引用一律降级。
    # 必须在 `module_grounded.reconcile` **之后**——那一步会把模块名改成有出处的
    # 真名并同步改「进入「X」」；先降级的话，X 已被换成占位，改名就无从下手了。
    # 判据是「需求原文与页面证据都没有」，所以需求里写明的字段名不受影响：
    # 页面没渲染出这个字段是**缺陷**，不是用例编造。
    ur_stat = {"demoted": 0, "loc": 0, "text": 0, "details": []}
    if merged:
        merged, ur_stat = fact_fill.demote_unref(
            merged, requirement, str((meta or {}).get("project") or ""),
            extra_cols=("测试步骤", "前置条件"))
        if ur_stat["demoted"]:
            _append_steps(jid, [
                f"[无出处降级] {ur_stat['demoted']} 条预期里有 {ur_stat['loc']} 处位置名、"
                f"{ur_stat['text']} 处文案在需求与页面证据里都查不到，已改为"
                f"「（页面名待确认）」/「（文案以实测为准）」："
                + "、".join(ur_stat["details"][:5])])
    # 实测口径核对（2026-11-14）：上面几道闸的判据都是「需求**或**快照里有就放行」，
    # 于是 PRD 自己写错的叫法永远过闸（PRD 与实现改名不一致时，全批沿用错名）。
    # 这里补最后一道：构件类引用名以**页面实测**为准——有快照且没这个词就标
    # 【待确认】并把同页近似真名写进备注，供评审 3 秒裁决；零快照不动（没有事实
    # 就没有资格判别人错）。只改词不改条数：功能没变只是叫法变了，整条降级会
    # 白扔一条可执行覆盖（用户 2026-11-14 明确要求）。
    if merged:
        from core.generator import fact_observed
        merged, ob_stat = fact_observed.verify(
            merged, str((meta or {}).get("project") or ""))
        if ob_stat["miss"]:
            _append_steps(jid, [
                f"[实测口径] {fact_observed.summary(ob_stat)}；"
                f"{ob_stat['miss']} 处构件名与页面实测不一致，已标【待确认】并附"
                f"同页真名候选：" + "、".join(ob_stat["details"][:5])])
    # 预期缺主语（「输入框显示为空」没写是哪个输入框）：从对应步骤借回控件名。
    # 必须排在 `demote_unref` **之后**——补进来的控件名来自步骤里的引号，若该名
    # 在需求/快照里查不到，先前那一步会把它换成「（页面名待确认）」，补主语就变成
    # 往句子里塞占位符。实测交付稿 12 句如此，执行人无法记录 PASS/FAIL。
    es_stat = {"filled": 0, "cases": 0, "details": []}
    if merged:
        from core.generator import expect_subject
        merged, es_stat = expect_subject.fill(merged)
        if es_stat["filled"]:
            _append_steps(jid, [f"[预期主语] {expect_subject.summary(es_stat)}："
                                + "、".join(es_stat["details"][:5])])
    # 预期禁裸占位（2026-11-06，三原则 #2）：文案是执行时才看得见的东西，
    # 摘掉「（文案以实测为准）」，留下可判定的谓语；摘空的行删掉并重排编号，
    # 摘完整句什么都不剩的由下一道 ask_park 退回待澄清。必须排在
    # `demote_unref` **之后**（它是占位符的生产者）与 `ask_park` **之前**
    # （空断言判定认「去掉占位符后剩什么」，先摘它才能判准）。
    ec_stat = {"stripped": 0, "lines": 0, "details": []}
    if merged:
        from core.generator import expect_clean
        merged, ec_stat = expect_clean.strip(merged)
        if ec_stat["stripped"]:
            _append_steps(jid, [f"[预期占位摘除] {expect_clean.summary(ec_stat)}："
                                + "、".join(ec_stat["details"][:5])])
    # 最后一道形态闸（2026-11-06）：标题写成问句、或预期去掉占位符后什么都不剩的
    # 条目，本来就没定口径（需求确实没写），留在用例表里只会白占编号——执行人做完
    # 动作不知道判 PASS 还是 FAIL。退回待澄清清单，让产品答一句。
    pk_stat = {"parked": 0, "ask": 0, "empty": 0, "details": []}
    if merged:
        from core.generator import ask_park
        merged, pk_stat = ask_park.park(merged)
        if pk_stat["parked"]:
            _append_steps(jid, [f"[待定口径回收] {ask_park.summary(pk_stat)}："
                                + "、".join(pk_stat["details"][:5])])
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
    if (not extra and not flow_extra and not ff_stat["filled"]
            and not mg_stat["renamed"]
            and not es_stat["filled"] and not ur_stat["demoted"]
            and not mm_stat["cleared"] and not mm_stat["replaced"]
            and not pk_stat["parked"] and not ec_stat["stripped"]):
        return out
    if (flow_extra or mg_stat["renamed"] or es_stat["filled"] or ur_stat["demoted"]
            or mm_stat["cleared"] or mm_stat["replaced"] or pk_stat["parked"]
            or ec_stat["stripped"]):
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
        merged, qc_stat = quality_close.close(merged)
        if qc_stat["anomaly_added"] or qc_stat["boundary_added"] or qc_stat["cleanup_fixed"]:
            _append_steps(jid, [f"[质量闭环] 补清理 {qc_stat['cleanup_fixed']}、"
                                f"异常 {qc_stat['anomaly_added']}、边界 {qc_stat['boundary_added']}"])
        out["cases"], out["count"] = merged, len(merged)
        merged_meta = dict(meta or {})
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
