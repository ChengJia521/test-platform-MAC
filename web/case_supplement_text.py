"""确定性收尾的「文本收口」段：事实落地 → 模块名/菜单核对 → 降级与回收。

从 `web/case_supplement.py` 拆出来（`supplement_matrix` 一个函数 321 行）。这里
只做「就地改已生成用例的文本」，不补用例、不写盘，也不碰任务调度；补用例与落盘
仍在 `case_supplement.py`，调用方路径不变。

**顺序是判据的一部分，不是风格**：每一步的前置依赖都写在原位置注释里（如
placeholder 纠正必须早于 drop_ungrounded、去引用降级必须晚于模块名核对）。
搬动/新增任何一步都要重跑 `tests/test_supplement_matrix_range.py` 的端到端用例。
"""

from __future__ import annotations

from web.job_store import _append_steps

__all__ = ["fix_text"]


def _ground(jid: str, merged: list, requirement: str, project: str,
            out: dict) -> tuple[list, dict]:
    """实测文案回填 + 占位降级 + 查无出处降级（事实层）。"""
    from core.generator import fact_fill
    merged, ff_stat = fact_fill.apply(merged, project)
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
    merged, ph_stat = fact_fill.fix_placeholder_prompt(merged, project)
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
    merged, ug_stat = fact_fill.drop_ungrounded(merged, requirement, project)
    if ug_stat["dropped"]:
        _append_steps(jid, [f"[可溯源] {ug_stat['dropped']} 条预期里的提示文案在需求原文"
                            "与实测文案里都查不到，已改为「文案以实测为准」："
                            + "、".join(ug_stat["details"][:5])])
    if ff_stat["filled"]:
        out["cases"] = merged
        _append_steps(jid, [f"[实测文案] {ff_stat['filled']} 条预期由【待确认】改为"
                            f"页面实测原文：" + "；".join(ff_stat["details"][:5])])
    return merged, {"ff": ff_stat, "dm": dm_stat, "ph": ph_stat,
                    "ev": ev_stat, "ug": ug_stat}


def _names(jid: str, merged: list, requirement: str,
           project: str) -> tuple[list, dict, dict]:
    """模块名（sheet 名）与「页面菜单」列出处核对。"""
    from core.generator import module_grounded
    # 模块名出处核对（2026-11-05 真机 77 条）：sheet 名就是评审执行时的入口页面，
    # 模型常把原文两个片段拼成一个**不存在**的页面名（实测 77/77 落在一个 PRD 里
    # 0 次出现的串上），而同一批用例的「页面菜单」列写的是真有出处的名字。
    # 放在文本定稿之后、写盘之前：改名要连步骤里的「进入「旧名」」一起换。
    mg_stat = {"renamed": 0, "unresolved": []}     # 空批次也要有值，下面几处直接取键
    mm_stat = {"checked": 0, "kept": 0, "cleared": 0, "replaced": 0, "details": []}
    if not merged:
        return merged, mg_stat, mm_stat
    merged, mg_stat = module_grounded.reconcile(merged, requirement, project)
    if mg_stat["renamed"] or mg_stat["unresolved"]:
        _append_steps(jid, [f"[模块名核对] {module_grounded.summary(mg_stat)}"])
    # 「页面菜单」列核对：这一列是**操作指令**，执行人照着它点菜单。写了原文与
    # 快照都查不到的路径，第一步就停住；`pre_cond` 还会把它抄进前置条件，
    # 一条假名扩散成两条。清空比留假名好——pre_cond 见空会写「菜单名以实测为准」。
    merged, mm_stat = module_grounded.reconcile_menu(merged, requirement, project)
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
                project,
                [{"question": f"模块「{m}」在需求原文与实测快照中都查不到对应页面，"
                              "请确认它属于哪个菜单页（决定用例归属的 sheet 名）。",
                  "ref": m} for m in mg_stat["unresolved"]],
                src="模块名核对")
        except Exception as e:      # noqa: BLE001  台账坏了不能拖垮生成
            _append_steps(jid, [f"[模块名核对] 追问台账写入失败：{type(e).__name__}: {e}"])
    return merged, mg_stat, mm_stat


def _final(jid: str, merged: list, requirement: str,
           project: str) -> tuple[list, dict]:
    """去引用降级 → 实测口径 → 补主语 → 摘占位 → 退回待澄清（形态层）。"""
    from core.generator import fact_fill, fact_observed
    # 最后一道（2026-11-06）：预期里仍查无出处的引号引用一律降级。
    # 必须在 `module_grounded.reconcile` **之后**——那一步会把模块名改成有出处的
    # 真名并同步改「进入「X」」；先降级的话，X 已被换成占位，改名就无从下手了。
    # 判据是「需求原文与页面证据都没有」，所以需求里写明的字段名不受影响：
    # 页面没渲染出这个字段是**缺陷**，不是用例编造。
    ur_stat = {"demoted": 0, "loc": 0, "text": 0, "details": []}
    ob_stat = {"miss": 0}
    es_stat = {"filled": 0, "cases": 0, "details": []}
    ec_stat = {"stripped": 0, "lines": 0, "details": []}
    pk_stat = {"parked": 0, "ask": 0, "empty": 0, "details": []}
    if not merged:
        return merged, {"ur": ur_stat, "ob": ob_stat, "es": es_stat,
                        "ec": ec_stat, "pk": pk_stat}
    merged, ur_stat = fact_fill.demote_unref(
        merged, requirement, project, extra_cols=("测试步骤", "前置条件"))
    if ur_stat["demoted"]:
        _append_steps(jid, [
            f"[无出处降级] {ur_stat['demoted']} 条预期里有 {ur_stat['loc']} 处位置名、"
            f"{ur_stat['text']} 处文案在需求与页面证据里都查不到，已改为"
            f"「（页面名待确认）」/「（文案以实测为准）」："
            + "、".join(ur_stat["details"][:5])])
        if ur_stat.get("evidenced"):
            _append_steps(jid, [f"[降级判据] 其中 {ur_stat['evidenced']} 条整句只剩"
                                f"「文案以实测为准」，已把对应步骤原文写进备注供执行人核对："
                                + "、".join(ur_stat["evidence_details"][:5])])
    # 实测口径核对（2026-11-14）：上面几道闸的判据都是「需求**或**快照里有就放行」，
    # 于是 PRD 自己写错的叫法永远过闸（PRD 与实现改名不一致时，全批沿用错名）。
    # 这里补最后一道：构件类引用名以**页面实测**为准——有快照且没这个词就标
    # 【待确认】并把同页近似真名写进备注，供评审 3 秒裁决；零快照不动（没有事实
    # 就没有资格判别人错）。只改词不改条数：功能没变只是叫法变了，整条降级会
    # 白扔一条可执行覆盖（用户 2026-11-14 明确要求）。
    merged, ob_stat = fact_observed.verify(merged, project)
    if ob_stat["miss"]:
        _append_steps(jid, [
            f"[实测口径] {fact_observed.summary(ob_stat)}；"
            f"{ob_stat['miss']} 处构件名与页面实测不一致，已标【待确认】并附"
            f"同页真名候选：" + "、".join(ob_stat["details"][:5])])
    # 预期缺主语（「输入框显示为空」没写是哪个输入框）：从对应步骤借回控件名。
    # 必须排在 `demote_unref` **之后**——补进来的控件名来自步骤里的引号，若该名
    # 在需求/快照里查不到，先前那一步会把它换成「（页面名待确认）」，补主语就变成
    # 往句子里塞占位符。实测交付稿 12 句如此，执行人无法记录 PASS/FAIL。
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
    from core.generator import expect_clean
    merged, ec_stat = expect_clean.strip(merged)
    if ec_stat["stripped"]:
        _append_steps(jid, [f"[预期占位摘除] {expect_clean.summary(ec_stat)}："
                            + "、".join(ec_stat["details"][:5])])
    # 最后一道形态闸（2026-11-06）：标题写成问句、或预期去掉占位符后什么都不剩的
    # 条目，本来就没定口径（需求确实没写），留在用例表里只会白占编号——执行人做完
    # 动作不知道判 PASS 还是 FAIL。退回待澄清清单，让产品答一句。
    from core.generator import ask_park
    merged, pk_stat = ask_park.park(merged)
    if pk_stat["parked"]:
        _append_steps(jid, [f"[待定口径回收] {ask_park.summary(pk_stat)}："
                            + "、".join(pk_stat["details"][:5])])
    return merged, {"ur": ur_stat, "ob": ob_stat, "es": es_stat,
                    "ec": ec_stat, "pk": pk_stat}


def fix_text(jid: str, merged: list, requirement: str, project: str,
             out: dict) -> tuple[list, dict]:
    """三段按固定顺序收口，返回 (用例表, 各段统计)。统计键供调用方判「有没有改」。"""
    merged, ground = _ground(jid, merged, requirement, project, out)
    merged, mg, mm = _names(jid, merged, requirement, project)
    merged, final = _final(jid, merged, requirement, project)
    stats = dict(ground)
    stats["mg"], stats["mm"] = mg, mm
    stats.update(final)
    return merged, stats
