"""「说明与覆盖自检」sheet 的逐行内容（从 sheets.py 拆出；只依赖 cases + meta）。"""

from __future__ import annotations

from core.generator import special_matrix as _sm

# 覆盖矩阵 A~I：维度 → (标题, 判定关键词)。判定只看用例实际内容，不采信声明。
DIM_ROWS = (
    ("A", "数据输入与校验（必填/唯一性/枚举/数值/长度/日期格式）",
     ("必填", "唯一", "重复", "枚举", "越界", "负数", "非数字", "长度", "超长",
      "字符", "格式", "日期", "数值", "为空")),
    ("B", "列表与查询（默认加载/精确/模糊/组合/重置/分页）",
     ("查询", "列表", "筛选", "重置", "分页", "排序", "搜索", "默认加载")),
    ("C", "鉴权与角色", ("未登录", "登录", "权限", "角色", "会话", "越权", "鉴权")),
    ("D", "资源标识（详情只读/编辑回显/删除确认/被引用禁止）",
     ("详情", "查看", "编辑", "回显", "删除", "引用")),
    ("E", "时间与状态（启用停用/有效期）",
     ("启用", "停用", "有效期", "生效", "失效", "状态")),
    ("F", "重复与一致性（连续点击/防重复/导入重复行）",
     ("连续点击", "重复提交", "幂等", "二次提交", "重复行", "连续两次")),
    ("G", "错误与可用性（提示指明字段/导入失败逐行可查/空结果不报错）",
     ("提示", "错误", "导入失败", "空结果", "无数据", "报错", "拦截")),
)
_NFR_KWS = ("性能", "并发", "响应时间", "sla", "吞吐", "压测")

FORMAT_NOTE = ("10 列固定（用例编号/用例标题/前置条件/测试步骤/预期结果/优先级/备注/"
               "页面菜单/测试结果/截图）；用例编号跨 sheet 全表连编、全表唯一（补录行"
               "续全表最大号、落在本 sheet 末段，故 sheet 内不一定连续）；优先级 P0/P1/P2；"
               "步骤以「1、」编号；预期与步骤一一对应；测试结果与截图生成阶段留空。")
PRIORITY_NOTE = ("P0=核心主流程、必填与唯一性校验、导入错误行拦截；"
                 "P1=常规查询/编辑/查看/删除/导入导出；"
                 "P2=边界值、超长截断、需求待确认场景。")


def _hit_count(cases: list[dict], kws: tuple[str, ...]) -> int:
    n = 0
    for c in cases:
        blob = " ".join(str(c.get(k) or "") for k in
                        ("用例标题", "测试步骤", "预期结果")).lower()
        if any(k.lower() in blob for k in kws):
            n += 1
    return n


def _chain_text() -> str:
    try:
        from core import model_config
        return " → ".join(model_config.status().get("chain") or []) or "未配置"
    except Exception:  # noqa: BLE001  配置坏了不该让写盘失败
        return "未配置"


def _method_rows(cases: list[dict], meta: dict) -> list[tuple[str, str]]:
    """设计方法覆盖（决策表/状态转换）：判不出就不写「未覆盖」，如实说不可判定。"""
    try:
        from core.generator import method_check as _mc
        res = _mc.analyze(str(meta.get("requirement") or ""), cases)
        rows = [("设计方法覆盖", res["summary"])]
        for line in _mc.gate_lines(res, 5):
            rows.append(("设计方法待补", line))
        return rows
    except Exception as e:  # noqa: BLE001  统计失败不该让写盘失败
        return [("设计方法覆盖", f"未统计（{type(e).__name__}: {e}）")]


def _validity_rows(cases: list[dict], meta: dict) -> list[tuple[str, str]]:
    """成立性核对（V1-V10，2026-11-04）：这条用例**是不是一条用例**。

    与上面的 8 维审计分工：8 维查「句子写得好不好」，这里查「能不能被执行、
    能不能判 PASS/FAIL、是不是需求说明栏的抄本」。放在交付结论之后——
    一批「看着像用例」的产出，先过这一关才轮得到谈质量分档。
    """
    try:
        from core.generator import case_validity as _cv
        res = _cv.judge_batch(cases, str(meta.get("requirement") or ""), str(meta.get("project") or ""))
        head = (f"成立 {res['valid']}/{res['total']} 条，重复覆盖组 {res['duplicate_groups']} 组" if res["invalid"] else f"成立 {res['valid']}/{res['total']} 条（四问全部通过）")
        # 「全部通过」不代表名字真在页面上，见「事实核对」维；提示行只报模糊问题不入坏码。
        head += "；本行只判「是不是一条用例」，名字/数值有没有出处见「事实核对」维"
        rows = [("成立性核对（V1-V10）", head)]
        if res.get("warnings"):
            rows.append(("成立性提示（V15/V16）", "｜".join(f"{k} {v} 条" for k, v in res["warnings"].items())))
        for k, v in res["by_rule"].items():
            rows.append((f"成立性 {k} {_cv.RULES[k]}", f"{v} 条"))
        # 前置要素覆盖：只做提示行，不进 judge 的成立/不成立（那是布尔结论，
        # 所有调用方按 `if bad:` 处理，提示混进去会被当成阻塞）。
        miss: dict[str, int] = {}
        for c in cases:
            for elem in _cv.missing_elems(str(c.get("前置条件") or "")):
                miss[elem] = miss.get(elem, 0) + 1
        if miss:
            rows.append(("前置要素覆盖",
                         "｜".join(f"{k} {v} 条缺" for k, v in miss.items())))
        for d in res["details"][:5]:
            rows.append(("成立性样例",
                         f"{d['id']} [{','.join(d['rules'])}] {d['title'][:44]}"))
        return rows
    except Exception as e:  # noqa: BLE001  判定失败不该让写盘失败
        return [("成立性核对（V1-V10）", f"未统计（{type(e).__name__}: {e}）")]


def _semantics_rows(cases: list[dict]) -> list[tuple[str, str]]:
    """用例语义自检 S1–S4（2026-12-04）：只报告不改文本。

    与 8 维审计的分工：8 维按正则/计数打分，这四类正则判不出来但人能一眼看出
    （前言自相矛盾、预期空槽、同模板换值、以实际表现为准）。
    """
    try:
        from core.generator import case_semantics
        return case_semantics.rows(case_semantics.scan(cases))
    except Exception as e:  # noqa: BLE001  语义自检失败不该让写盘失败
        msg = f"未检测（{type(e).__name__}: {e}）"
        # 与 case_semantics.rows 同为 5 行：宽口径分列，兜底也不能少一行
        return ([(f"用例语义 S{k}", msg) for k in (1, 2, 3, 4)]
                + [("用例语义 S3 宽口径", msg)])


def selfcheck_rows(groups: dict[str, list[dict]], cases: list[dict],
                   meta: dict | None = None) -> list[tuple[str, str]]:
    """「说明与覆盖自检」逐行内容：全部按本次结果动态填。"""
    meta = dict(meta or {})
    doc = str(meta.get("source_doc") or "").strip() or "未记录（本次生成未携带来源文档名）"
    ver = str(meta.get("version") or "").strip()
    chapters = str(meta.get("chapters") or "").strip() or "全部上传章节"
    sheets = "；".join(f"{name} {len(g)} 条" for name, g in groups.items()) or "无"
    # 交付结论放第一行：评审先看「能不能交付」，8 维分与生成期自检分开报。
    rows: list[tuple[str, str]] = []
    # 覆盖缺口先算一次：判定行与明细行共用同一份结果，避免页面自相矛盾。
    gap = None
    try:
        from core.generator import coverage_gap as _cg
        gap = _cg.report(cases, str(meta.get("requirement") or ""),
                         str(meta.get("project") or ""),
                         scope_keys=meta.get("scope_keys"))
    except Exception:  # noqa: BLE001  缺口统计失败不该让写盘失败
        gap = None
    # 判定在最前，分数是解释。
    try:
        from core.generator.delivery_verdict import row as _vrow
        rows.append(_vrow(cases, str(meta.get("requirement") or ""),
                          str(meta.get("project") or ""), coverage_gap=gap,
                          scope_keys=meta.get("scope_keys"),
                          failed_units=meta.get("missing_units")))
    except Exception as e:  # noqa: BLE001  判定失败不该让写盘失败
        rows.append(("可交付判定", f"未判定（{type(e).__name__}: {e}）"))
    try:
        from core.generator.delivery_verdict import dim_text as _dim_text
        rows.append(("维度终检", _dim_text(cases, str(meta.get("requirement") or ""))))
    except Exception as e:  # noqa: BLE001  终检失败不挡自检页
        rows.append(("维度终检", f"未统计（{type(e).__name__}: {e}）"))
    # 覆盖缺口：汇总一行 + 明细（需人工补的排前面）。只报不改——补用例等于编造。
    if gap is not None:
        try:
            from core.generator import coverage_gap as _cg2
            rows.append(("覆盖缺口", _cg2.summary_line(gap)))
            rows.extend(_cg2.detail_lines(gap))
        except Exception as e:  # noqa: BLE001  缺口统计失败不该让自检页写不出来
            rows.append(("覆盖缺口", f"未统计（{type(e).__name__}: {e}）"))
    # 物尽其用追溯：PRD 元素 ↔ 测试点 ↔ 用例，未用元素清单直接进自检页。
    try:
        from core.generator.review_trace import selfcheck_rows as _sc_rows
        rows.extend(_sc_rows(str(meta.get("project") or ""), cases, meta.get("scope_keys")))
    except Exception as e:  # noqa: BLE001  追溯失败不挡自检页
        rows.append(("未用 PRD 元素", f"未统计（{type(e).__name__}: {e}）"))
    # 编号是模块内连号，F 维按 (模块, 编号) 判重；还原的用例要回填模块字段。
    for _name, _g in (groups or {}).items():
        for _c in _g or []:
            _c.setdefault("模块", _name)
    try:
        from core.generator import audit8 as _a8

        _res = _a8.audit(cases, str(meta.get("requirement") or ""),
                         str(meta.get("project") or ""))
        # 三档结论只由判定行给，这里只留分数与 0 分项。
        rows.append(("交付结论", str(_res["summary"]).split("｜", 1)[-1]))
        for _s in _res["scores"]:
            if _s["score"] < 2:
                rows.append((f"审计 {_s['dim']} {_a8.DIMMETA[_s['dim']]}",
                             f"{_s['score']}/2：{_s['evidence'][:120]}"))
    except Exception as e:  # noqa: BLE001  审计失败不该让写盘失败
        rows.append(("交付结论", f"未审计（{type(e).__name__}: {e}）"))
    rows += _validity_rows(cases, meta)
    rows += _semantics_rows(cases)
    from core.generator import audit8_judge as _aj
    _hol = _aj.hollow_lines(cases)
    rows.append(("空心残句", f"{len(_hol)} 条" + ("：" + "；".join(_hol[:3]) if _hol else "")))
    _scope = "、".join(str(k) for k in (meta.get("scope_keys") or []))
    rows += [
        ("依据文档", f"{doc}（版本：{ver or '未标注'}；覆盖章节：{chapters}）"),
        ("本次章节", _scope or "未携带（按需求原文）"),
        ("覆盖页签", sheets),
        ("用例总数", f"{len(cases)} 条"),
    ]
    from core.agents.case_agent.write_recover import dropped_rows as _dropped
    from core.agents.case_agent.write_recover import outline_text as _outline_text
    from core.agents.case_agent.write_recover import dup_row as _dup_row
    from core.agents.case_agent.write_recover import drift_row as _drift_row
    rows += _dropped(meta)            # 被拦用例的去处（返工 1）
    _row = _dup_row(cases)            # 跨批疑似重复（返工 3）：只报不删
    if _row:
        rows.append(_row)
    rows.append(_drift_row(cases))    # 两轮漂移（无基线如实说明，不冒充 0）
    # 部分失败留痕（2026-12-03 评审第 5 条）：缺的模块不会自己长出来，必须写进
    # 评审第一眼看的这张表。单元名与块序来自分批结果，这里不含任何项目事实。
    _miss = [m for m in (meta.get("missing_units") or []) if isinstance(m, dict)]
    if _miss:
        from core.agents.case_agent.write_recover import unit_name as _un
        _names = [_un(m) for m in _miss[:12]]
        rows.append(("未生成单元", "；".join(_names)
                     + ("…" if len(_miss) > 12 else "")
                     + "。其余模块可交付，请手动补齐或重跑这些单元"))
    # 标题去重必须报出来（2026-11-05 实测）：同模块同名用例在落盘前被删，此前
    # meta 里留了痕但没上表，用户只看到「通过 90 条 / 文件 77 条」对不上账，
    # 完全不知道少了 13 条、少的是哪些。删得对，但必须让人看得见。
    dedup = meta.get("title_dedup") or {}
    if dedup.get("dropped") or dedup.get("renamed"):
        rows.append(("标题去重",
                     f"删除 {dedup.get('dropped', 0)} 条（同模块标题完全相同，"
                     f"执行动作与落点一样，不可能发现新缺陷）；"
                     f"改名 {dedup.get('renamed', 0)} 条（跨模块同名，标题补模块名区分）"))
        for t in (dedup.get("detail_drop") or [])[:6]:
            rows.append(("标题去重明细", f"删除：{t}"))
    # P0 占比体检（只警示不拦）：占比超阈值时把警示与 P0 清单一起写进自检表，
    # 人工打开文件第一眼就能看到「这批判例是不是把什么都标成 P0 了」。
    try:
        from core.generator import priority_ratio as _pr
        res = _pr.analyze(cases, project=str(meta.get("project") or ""))
        rows.append(("P0 占比", res["summary"]))
        for line in _pr.warning_lines(res):
            rows.append(("P0 占比警示", line))
    except Exception as e:  # noqa: BLE001  统计失败不该让写盘失败
        rows.append(("P0 占比", f"未统计（{type(e).__name__}: {e}）"))
    rows += [
        ("生成方法", f"平台自动生成（用例生成 Agent）· 模型链：{_chain_text()}"),
        ("RAG 检索状态", str(meta.get("rag") or "").strip() or "未执行"),
        # 大纲漏点：read_chapter 给了 TP 点，落库时点名没被任何用例覆盖的那些。
        # 放自检页是因为它最容易被当成「模型的私事」——执行的人看不到，
        # 漏点就永远是漏点（2026-12-14 评审 D）。
        ("测试点大纲", _outline_text(meta)),
    ]
    # 环境符合度（方案 2，只报告不改写）：拿环境侦察事实核对这批用例的枚举取值，
    # 并统计「注入后可消除的待确认」。零侦察项目如实说明，不报任何越界。
    if str(meta.get("project") or "").strip():
        # 环境档案先行：账号/数据/依赖是侦察拿不到的三类事实，报告先说清
        # 「给没给」。没给不是错误，但必须让看报告的人知道缺口在哪。
        try:
            from core.generator import env_profile as _ep
            rows.append(("环境档案", _ep.summary(str(meta.get("project") or ""))))
        except Exception as e:  # noqa: BLE001  档案坏了不该让写盘失败
            rows.append(("环境档案", f"未统计（{type(e).__name__}: {e}）"))
        try:
            from core.generator import env_audit as _ea
            res = _ea.audit(cases, str(meta.get("project") or ""))
            rows.append(("环境符合度", _ea.summary(res)))
            _snap = _ea.snapshot_line(res)
            if _snap:
                # 核对结论的可信度 = 快照的可信度：报告必须自己交代数据是哪天的，
                # 过期就要说「仅供参考」，否则环境改版后旧结论会被当成现状。
                rows.append(("环境快照", _snap))
            for line in _ea.warning_lines(res):
                rows.append(("环境核对警示", line))
        except Exception as e:  # noqa: BLE001  核对失败不该让写盘失败
            rows.append(("环境符合度", f"未统计（{type(e).__name__}: {e}）"))
    for _key, label, kws in DIM_ROWS:
        n = _hit_count(cases, kws)
        # 口径写明是「关键词命中」而不是「真覆盖」：2026-11-03 实测这个数字
        # 虚高得离谱（页面没有列表、没有分页，B 维却报 48/50 条覆盖），
        # 评审据此判断「这块测透了」就是被误导。命中数只能当线索，
        # 覆盖与否以下面的「事实核对」为准。
        rows.append((f"{_key} {label}",
                     (f"关键词命中 {n} 条（命中数≠覆盖数，以「事实核对」为准）"
                      if n else "未触发（本批未产出该维度用例）")))
    # 需求点账本（2026-11-04）：覆盖不再只是「关键词命中几条」，而是「从 PRD
    # 确定性抽出来的需求点里，有多少条被本批用例映射到」。分母来自原文，
    # 不随模块怎么切、优先级怎么填而变——这是评审能复核的那个数。
    req = str(meta.get("requirement") or "")
    if req:
        try:
            from core.generator import rule_ledger as _rl
            _proj = str(meta.get("project") or "")
            # 分母口径与 coverage_gap 一致；有原子规则清单时按规则名点缺口。
            rows.extend(_rl.rows_for_project(_proj, cases, req,
                                             meta.get("scope_keys") or []))
        except Exception as e:  # noqa: BLE001  统计失败不该让写盘失败
            rows.append(("需求点覆盖（账本）", f"未统计（{type(e).__name__}: {e}）"))
        try:
            from core.generator import scope_guard as _sg
            rows.append(("串台核对",
                         _sg.check(cases, req,
                                   str(meta.get("project") or "")).summary()))
        except Exception as e:  # noqa: BLE001  核对失败只在自检行显示"未统计"，不拦写盘
            rows.append(("串台核对", f"未统计（{type(e).__name__}: {e}）"))
        try:
            from core.generator import sections as _sec
            _imp = _sec.impact_sections(req)
            rows.append(("改动作用域",
                         f"变更段 + 受影响章节共 {len(_imp)} 段："
                         + "、".join(t[:16] for t, _c in _imp[:8])))
        except Exception as e:  # noqa: BLE001  同上，统计失败不拦写盘
            rows.append(("改动作用域", f"未统计（{type(e).__name__}: {e}）"))
        try:
            from core.generator import gate_sections as _gs
            _thr = _gs.threshold_section(cases, req)
            rows.append(("阈值边界（trio）", _thr["summary"]))
        except Exception as e:  # noqa: BLE001  同上，统计失败不拦写盘
            rows.append(("阈值边界（trio）", f"未统计（{type(e).__name__}: {e}）"))
    # 口径提醒单列一行（全局固定）：上面每行的括号提醒只在该维度有命中时
    # 才出现，批次里某个维度为 0 时整表就看不到这句提醒——而「为 0」恰恰
    # 是最需要提醒的时候（可能是维度没覆盖，也可能是关键词没命中）。
    rows.append(("覆盖口径", "各维度的数字是「关键词命中条数」，命中数≠覆盖数；覆盖与否以「事实核对」维为准（该维给出控件与数值的事实核对结果）"))
    rows.append(_sm.scenario_row(cases, req))
    # 权限/依赖/幂等/安全缺的是 PRD 口径，平台不臆造而是进待澄清清单追问；
    # 这里给一行汇总，打开文件就知道「缺的那些已经问出去了」。
    try:
        from core.generator import dim_questions as _dq
        rows.append(("维度缺口追问",
                     _dq.summary(_dq.collect(groups, str(meta.get("requirement") or "")))))
    except Exception as e:  # noqa: BLE001  统计失败不该让写盘失败
        rows.append(("维度缺口追问", f"未统计（{type(e).__name__}: {e}）"))
    # 待澄清收敛：同类问题在清单里已合并为一次提问（清单行数 = 实际要回答的问题数）。
    # 这里只做只读计数——绝不能在这里再调 collect_pending：它会就地回写编号，
    # 第二次编号会覆盖第一次写进备注的 T-xx（两次分组结果不同时备注就指错了）。
    # 计数以调用方算好的 meta["pending_count"] 为准：只数「正文带【待确认】的用例」
    # 会说「无需产品确认」，而同一张表下面又写着「共 N 条待澄清/口径问题」。
    try:
        from core.agents.case_agent import sheets as _sh
        n_cases = sum(1 for c in cases if _sh._is_pending(c))
        n_scope = sum(1 for c in cases if _sh._scope_of(c))
        n_total = meta.get("pending_count")
        n_total = int(n_total) if isinstance(n_total, int) else n_cases + n_scope
        if n_total:
            bits = ([f"缺输入信息 {n_total - n_scope} 问"] if n_total - n_scope else []) \
                + ([f"业务口径 {n_scope} 问（用例按某一口径假设编写，结论待确认）"]
                   if n_scope else [])
            rows.append(("待澄清收敛",
                         f"需产品回答 {n_total} 问（{'、'.join(bits)}），同类已合并，"
                         "明细见追问文档"
                         + (f"；其中 {n_cases} 条正文带【待确认】标记"
                            if n_cases else "")))
        else:
            rows.append(("待澄清收敛", "无需产品确认的缺输入信息"))
    except Exception as e:  # noqa: BLE001  统计失败不该让写盘失败
        rows.append(("待澄清收敛", f"未统计（{type(e).__name__}: {e}）"))
    # 事实核对（2026-11-03 新增）：拿需求原文 + 侦察快照逐条核对控件与边界值。
    # 自检表原先只数条数不查真伪，虚高的覆盖数会误导评审——这一维给出
    # 「哪条用例引用了页面上不存在的控件」的具体清单。
    try:
        from core.generator import fact_audit as _fa
        _req = str(meta.get("requirement") or "")
        _proj = str(meta.get("project") or "")
        res = None
        if not _req.strip():
            # 没有需求原文时「查无实据」是废话不是缺陷：宁可写没核对，
            # 也不能把每处页面/菜单名都报成编造（2026-12-01 实测 636 处假阳）。
            rows.append(("事实核对", "未核对：本次重算未提供需求原文，"
                                     "页面/菜单/字段名的出处无从比对"))
        else:
            res = _fa.audit(cases, _req, _proj,
                            module_names=set(groups or {}))
    except Exception as e:  # noqa: BLE001  统计失败不该让写盘失败
        rows.append(("事实核对", f"未统计（{type(e).__name__}: {e}）"))
        res = None
    if res:
        rows.append(("事实核对", res["summary"]))
        for line in _fa.warning_lines(res, 5):
            rows.append(("事实核对警示", line))
    rows += _no_page_rows(groups)
    rows += _method_rows(cases, meta)
    if str(meta.get("openapi") or "").strip():
        rows.append(("H 接口契约", f"已覆盖（{meta['openapi']}）"))
    else:
        rows.append(("H 接口契约", "未触发（本次未提供 OpenAPI 定义）"))
    nfr = _hit_count(cases, _NFR_KWS)
    if nfr:
        rows.append(("I 非功能", f"已覆盖（{nfr} 条）"))
    else:
        rows.append(("I 非功能", "未触发（PRD 未提 SLA/性能指标）"))
    rows += [("格式说明", FORMAT_NOTE), ("优先级口径", PRIORITY_NOTE)]
    return rows


def _no_page_rows(groups: dict[str, list[dict]]) -> list[tuple[str, str]]:
    """整单元没有页面入口的模块单列一行：这类单元本就没有独立页面，留空不是缺数。

    PRD 原文（某项目 4.35–4.38/4.41–4.43）写的是「无独立页面，用户可见表现为…」，
    此前空列被当成生成失败，评审反复追问（2026-12-01）。
    """
    blank = [m for m, cs in (groups or {}).items()
             if cs and not any(str(c.get("页面菜单") or "").strip() for c in cs)]
    if not blank:
        return []
    return [("无独立页面入口", f"{len(blank)} 个单元：{'、'.join(blank[:12])}"
             + ("…" if len(blank) > 12 else "")
             + "（PRD 说明无独立页面，用户可见表现为功能结果，非缺数）")]


__all__ = ["DIM_ROWS", "FORMAT_NOTE", "PRIORITY_NOTE", "selfcheck_rows"]


