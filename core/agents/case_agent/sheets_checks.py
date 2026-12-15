"""「说明与覆盖自检」的逐项核对（从 sheets_selfcheck 拆出，2026-12-09）。

拆的理由：sheets_selfcheck 顶到 400 行红线，而这块只依赖 `cases + meta`、纯计算
不碰 openpyxl，和「整体逐行拼表」没有耦合。加新核对项（后台实现语言/章节归属）
不再挤占那边的预算。

对外的名字仍从 sheets_selfcheck 取（它转发导入），调用方不用改。
"""

from __future__ import annotations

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
        for d in res["details"][:5]:
            rows.append(("成立性样例",
                         f"{d['id']} [{','.join(d['rules'])}] {d['title'][:44]}"))
        return rows
    except Exception as e:  # noqa: BLE001  判定失败不该让写盘失败
        return [("成立性核对（V1-V10）", f"未统计（{type(e).__name__}: {e}）")]




def _chapter_rows(cases: list[dict], meta: dict) -> list[tuple[str, str]]:
    """后台实现语言 + 章节归属核对（2026-12-09，只报不改，各自一行）。

    名字有出处 ≠ 章节对：字段串章节/操作无出处、预期写成后台实现，三类错靠
    事后人工翻稿最贵、靠生成期自查最便宜。语义自检已由 case_semantics 报过，
    这里只补这两项。
    """
    rows: list[tuple[str, str]] = []
    try:
        from core.generator import backend_lang as _bl
        _hit = _bl.audit(cases)
        _name = "、".join(f"第{h['位置']}条" for h in _hit[:3])
        _txt = _bl.summary(_hit)
        _impl = [h for h in _hit if h.get("步骤")]
        _exp = [h for h in _hit if h.get("句")]
        if _hit:                         # 指明是哪一条、哪一列，评审不用逐条翻稿
            _txt += (f"（{_name}{'等' if len(_hit) > 3 else ''}；步骤问题 {len(_impl)} 条、"
                     f"预期问题 {len(_exp)} 条）" if _impl and _exp
                     else f"（{_name}{'等' if len(_hit) > 3 else ''}）")
        rows.append(("后台实现语言", _txt))
    except Exception as e:  # noqa: BLE001  统计失败不该让写盘失败
        rows.append(("后台实现语言", f"未统计（{type(e).__name__}: {e}）"))
    if str(meta.get("requirement") or "").strip():
        try:
            from core.generator import case_chapter_row as _cr
            _row = _cr.row(cases, str(meta.get("requirement") or ""),
                           str(meta.get("project") or ""))
            if _row:
                rows.append(_row)
        except Exception as e:  # noqa: BLE001  章节库读失败时不出这一行，其余核对照旧
            rows.append(("章节归属核对", f"未统计（{type(e).__name__}: {e}）"))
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


_DELIVERY = (
    "步骤可执行（无抓包/重放/改请求/调接口/查库/看日志）",
    "预期可判定（提示/显示带宾语、无仅否定式主断言、无以实测为准）",
    "一行一动作、步骤与预期编号对齐、单条 ≤6 步",
    "预期无后台语言",
    "无套话/残句",
    "引号内名称有出处",
    "备注 ≤80 字",
)


def _pos(cases: list[dict], title: str) -> int:
    """按标题找回用例序号（1 起）：明细行要能指名道姓，找不到就写 0。"""
    for i, c in enumerate(cases or [], 1):
        if isinstance(c, dict) and str(c.get("用例标题") or "") == str(title or ""):
            return i
    return 0


def _fact_hits(cases: list[dict], meta: dict) -> list[tuple[int, str, str]]:
    """第 6 条复用「事实核对」维的数据（不另立判据），只把它折成逐条明细。"""
    try:
        from core.generator import fact_audit as _fa
        res = _fa.audit(cases, str(meta.get("requirement") or ""),
                        str(meta.get("project") or ""))
    except Exception:  # noqa: BLE001  核对失败不影响其余 6 条
        return []
    out: list[tuple[int, str, str]] = []
    for title, name in res.get("bad_controls") or []:
        out.append((_pos(cases, title), str(title), f"控件【{name}】需求与侦察里都没有"))
    for title, val in res.get("bad_numbers") or []:
        out.append((_pos(cases, title), str(title), f"数值「{val}」来源不明"))
    refs = res.get("refs") or {}
    for key, why in (("bad_pages", "页面名查无出处"), ("bad_menus", "菜单名查无出处"),
                     ("unstated_refs", "引号内名称需求未写"), ("bad_fields", "字段名查无出处"),
                     ("ungrounded_menus", "菜单名需求未写"), ("role_confused", "角色名混用"),
                     ("clause_as_ctrl", "把条款当控件引用")):
        for item in refs.get(key) or []:
            title = item[0] if isinstance(item, (list, tuple)) and item else str(item)
            out.append((_pos(cases, title), str(title), why))
    return out


def _delivery_hits(cases: list[dict], meta: dict) -> list:
    from core.generator import backend_lang as _bl
    from core.generator import case_semantics_fix as _cf
    from core.generator import expect_clean as _ec

    hits: list = [[] for _ in _DELIVERY]
    for i, c in enumerate(cases or [], 1):
        if not isinstance(c, dict):
            continue
        title = str(c.get("用例标题") or "")
        step_txt = str(c.get("测试步骤") or "")
        steps = [x for x in step_txt.splitlines() if x.strip()]
        exp = str(c.get("预期结果") or "")
        exp_lines = [x for x in exp.splitlines() if x.strip()]
        for s in _bl.unpaged_steps(step_txt):
            hits[0].append((i, title, f"步骤「{s[:16]}」页面做不出来"))
        for d in _ec.dangling_lines(exp):
            hits[1].append((i, title, f"「{d[:16]}」动词后没有宾语"))
        for d in _ec.negation_only_lines(exp):
            hits[1].append((i, title, f"「{d[:16]}」只有否定式断言"))
        if "以实测为准" in exp:
            hits[1].append((i, title, "预期仍写「以实测为准」"))
        if len(steps) > 6:
            hits[2].append((i, title, f"{len(steps)} 步超 6"))
        elif exp_lines and len(exp_lines) != len(steps):
            hits[2].append((i, title, f"步骤 {len(steps)} / 预期 {len(exp_lines)} 不对齐"))
        for b in _bl.backend_lines(exp):
            hits[3].append((i, title, f"「{b[:20]}」"))
        for g in _cf.cliche_lines(exp):
            hits[4].append((i, title, f"「{g[:20]}」"))
        note = str(c.get("备注") or "")
        if len(note) > 80:
            hits[6].append((i, title, f"备注 {len(note)} 字"))
    # 第 6 条要「出处」，没给需求原文就无从判断：报「未统计」（None）而不是「合格」。
    hits[5] = (_fact_hits(cases, meta)
               if str(meta.get("requirement") or "").strip() else None)
    return hits


def _delivery_rows(cases: list[dict], meta: dict) -> list[tuple[str, str]]:
    """交付判定清单（7 条，2026-12-09）：直接回答「能不能交付」，不再只给分数。

    与下面 DIM_ROWS 的分工：那边是关键词命中（覆盖线索），这边逐条判「执行人做不
    做得下去、判不判得了 PASS/FAIL」。不合格明细沿用「事实核对警示」的明细形态
    （标签 + 文本进同一张表），评审不用自己翻稿对号。
    """
    hits = _delivery_hits(cases, meta)

    def _n(h) -> int:
        """不合格「条」= 用例数：同一条用例可能命中多处（空宾语 + 否定式 + 以实测为准）。"""
        return len({p for p, _t, _w in (h or [])})

    n_ok = sum(1 for h in hits if h == [])
    head = "｜".join(
        (f"第{i}条 {name}：未统计（未提供需求原文，无从判断出处）" if h is None
         else f"第{i}条 {name}：不合格 {_n(h)} 条" if h
         else f"第{i}条 {name}：合格")
        for i, (name, h) in enumerate(zip(_DELIVERY, hits), 1))
    rows: list[tuple[str, str]] = [
        ("交付判定清单", f"合格 {n_ok}/7 条（{len(cases or [])} 条用例）｜{head}")]
    for i, h in enumerate(hits, 1):
        for pos, title, why in (h or [])[:5]:
            rows.append(("交付判定警示", f"第{i}条：第{pos}条「{title[:20]}」{why}"))
        if h and len(h) > 5:
            rows.append(("交付判定警示", f"第{i}条：另有 {len(h) - 5} 条未逐条列出"))
    return rows


__all__ = ["DIM_ROWS", "_chapter_rows", "_delivery_rows", "_hit_count", "_method_rows",
           "_no_page_rows", "_semantics_rows", "_validity_rows", "_NFR_KWS"]
