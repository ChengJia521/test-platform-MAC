"""字段规格 → 逐字段校验用例矩阵（通用规则，2026-10-31）。

结果层的已知缺口：只出「正常/异常/边界」的粗颗粒用例，缺「每个受约束字段
逐条正反校验」——长度只测超长不测恰好、负数/非数字不拦、枚举越界不测、
唯一性不测改重。本模块把 field_spec 抽出来的规格按类目确定性展开成用例：

    required   → 1 条【异常】空值拦截
    max_len N  → 2 条【边界】恰好 N 可保存 / N+1 被拦截（正反双向）
    区间 lo~hi → 4 条【边界】恰好 hi / 超过上限（hi+1）/ 恰好 lo / 低于下限（lo-1）
    min_len    → 1 条【边界】下限-1 被拦截 + 1 条 T-xx 待澄清（上限 PRD 没写）
    nonneg     → 2 条【异常】负数 / 非数字字符被拦截
    alnum      → 1 条【异常】含特殊字符被拦截
    date       → 1 条【异常】非 YYYY-MM-DD 被拦截
    enum       → 2 条【异常】表单录入 / 导入 越界值被拦截
    unique     → 2 条【异常】重复值被拦截 / 编辑改重（排除自身）

长度只按 PRD 明文写的内容出边界：写了区间才双向，只写上限就不造下限，
只写下限就不造上限（上限留待澄清）。

PRD 没写死的（拦截文案、0 值是否允许、舍入/精度、关联校验）不替产品拍板：
该条预期带【待确认】、备注写「待产品确认：…」，由 sheets 统一编号进待澄清清单。
"""

from __future__ import annotations

import re
from collections import Counter

from core.generator.action_plan import action_plan
from core.generator.case_skeleton import case as _case, pending as _pending  # noqa: F401
from core.generator.field_matrix_build import build_cases  # noqa: F401
from core.generator.field_spec import extract

def _sections(text: str) -> list[tuple[str, str]]:
    """按章节切段。切分规则收口到 `sections.split`（唯一实现）：
    只认结构（markdown 标题 / 【编号 标题】/ 编号小标题），不认业务词。

    为什么必须收口：这里原来只认「## 主需求章节 X」与「【5.1 X】」两种写法，
    真实 PRD 用 `### 3.1.1.1.1 X`，一个都不命中 → 整篇 11905 字切成 1 段，
    于是所有页签共用同一个动作（实测【开始查询】），跨章串台由此产生
    （2026-11-04 定位）。保留本函数名，调用方不用改。
    """
    from core.generator import sections

    return sections.split(text)


def _scope_sections(text: str) -> list[tuple[str, str]]:
    """补全层的作用域章节。

    `impact_sections` = 变更段 + 变更点名的基线章节。用它的原因写在
    `sections.impact_sections` 的 docstring 里：阈值与字段约束常常仍写在基线
    章节的表格中，只吃变更段会让这些约束一条都补不出来。
    """
    from core.generator import sections

    return sections.impact_sections(text)


_WORD = re.compile(r"[\u4e00-\u9fa5A-Za-z]")


def _core(s: str) -> str:
    """去掉章节号、标点、空白，只留名字本体（「3.1.1.2.1 多车查询」→「多车查询」）。"""
    return "".join(_WORD.findall(str(s or "")))


def _diff_chars(a: str, b: str) -> int:
    """两个名字的多重字符差异数（「甲类查询」vs「乙类查询」→ 2）。"""
    ca, cb = Counter(a), Counter(_core(b))
    return sum(((ca - cb) + (cb - ca)).values())


_TAIL_PAREN = re.compile(r"[（(][^（()）]{2,30}[)）]\s*$")


def _key(module: str, title: str) -> str:
    """去重键：同模块内、去掉末尾「（模块名）」后缀后同名即视为重复。

    写盘时重名标题会被自动补后缀（`X` → `X（模块名）`），于是同一个补全器跑两次
    就产出一对「X」与「X（模块名）」——标题不同、步骤与预期一字不差，评审一眼
    看出是凑数（2026-11-06 实测同模块内 3 组 6 条）。
    """
    return f"{str(module or '').strip()}|{_TAIL_PAREN.sub('', str(title or '')).strip()}"


def _match_module(title: str, names: list[str]) -> str:
    """章节标题 → 已有模块名；不够像就返回空（调用方用章节短名新建模块）。

    判据用**重合比例**而不是重合字数：模型给的模块名往往只有两三个字和章节
    相同，按字数算 8 个章节会全落到同一个模块里——实测 6 个不同页面被塞进
    同一个 sheet，评审没法按页执行。
    只有 1 个已有模块时直接复用：单模块项目里新建章节模块会把同一功能劈成两页。

    还要挡**差一两个限定字**的情形：「全量 X 查询」与「单个 X 查询」字符集重合
    7/8，单看比例会判成同一页，差的却是数量限定词——塞进同一个 sheet 就是串台
    （2026-11-06 实测：一个页面新增的 11 条校验用例全落到了另一个页面的 sheet）。
    """
    if not names:
        return ""
    if len(names) == 1:
        return names[0]
    core = _core(title)
    tset = set(core)
    best, score = "", 0.0
    for nm in names:
        nset = set(_core(nm))
        if not nset:
            continue
        # Jaccard 而不是「交集/模块名长度」：后者让短名占尽便宜——四个字的短页面名
        # 任何含这四个字的章节都能拿满分，真正的长名反而选不上。
        s = len(tset & nset) / len(tset | nset)
        if s > score:
            best, score = nm, s
    if best and _diff_chars(core, best) >= 2:
        return ""
    return best if score >= 0.6 else ""


def _by_body(body: str, names: list[str]) -> str:
    """标题认不出页面时，用**正文**里最像的已有模块兜底。

    文档级标题（「本次发版改动 · 本次测试重点」）的分节没有自己的页面，但它
    的正文会点名受影响的页面；按字符重合挑最像的那个，比一律塞进第一个模块准确。
    """
    head = str(body or "")[:400]
    best, score = "", 0.0
    for nm in names:
        nset = set(str(nm))
        if not nset:
            continue
        s = len([ch for ch in nset if ch in head]) / len(nset)
        if s > score:
            best, score = nm, s
    return best if score >= 0.6 else ""


def supplement(requirement: str, cases: list[dict],
               t_start: int = 1) -> tuple[list[dict], dict]:
    """在已有用例上补字段校验矩阵；返回 (新增用例, 统计)。

    只补「标题没出现过」的用例；模块名优先按章节标题匹配已有模块，
    匹配不上退回现有用例里最常见的那一个（没有就用「字段校验矩阵」）。
    """
    from collections import Counter
    names = [n for n, _ in Counter(
        str(c.get("模块") or "").strip() for c in cases
        if str(c.get("模块") or "").strip()).most_common()]
    # 去重键带模块：「单条件精确查询」这类用例每个模块都该有一条，按标题全局
    # 去重会让除第一个模块以外的章节一条正向都补不出来（E 维度模块偏科的主因）。
    titles = {_key(c.get("模块"), c.get("用例标题"))
              for c in cases}
    menus = {str(c.get("模块") or "").strip(): str(c.get("页面菜单") or "").strip()
             for c in cases}
    added: list[dict] = []
    trio_done: set = set()      # 同一阈值在多个章节重复出现时只处理一次
    scene_sigs: set = set()     # 呈现用例的断言签名（跨小节去重，见下）
    stats = {"sections": 0, "specs": 0, "added": 0, "chapters": [],
             "ext": 0, "dim": 0, "scope": len(_scope_sections(requirement))}
    for title, body in _scope_sections(requirement):
        from core.generator import sections as _sec
        module = (_match_module(title, names) or _sec.short_title(title)
                  or _by_body(body, names)
                  or (names[0] if names else "字段校验矩阵"))
        menu = menus.get(module, "")
        # 菜单名取不到就**留空**，不再拿模块名兜底（2026-11-06）：模块名是章节
        # 标题的短名，页面上不一定有一行一模一样的字；拿它当菜单名写进
        # 「经菜单「X」」，执行人第一步就找不到入口（实测 11 条全停在这一步）。
        # 空值让 `pre_cond` 写「菜单名以实测为准」，好过写一个假的。
        plan = action_plan(body)
        # 幂等（I）/ 依赖（D）两维**先跑**，且不依赖字段规格：这两项恰恰常出现在
        # 「只讲流程、不讲字段」的章节（数据同步、回调通知），挂在 specs 判空之后
        # 会被整段跳过（实测该章节 specs=0，dim 用例一条都补不出来）。
        from core.generator import dim_auth, dim_ext
        de = dim_ext.build(body, module, menu, plan)
        # 权限（A）同理：信号在「只讲角色、不讲字段」的章节里，挂在 specs 后面会漏。
        de += dim_auth.build(body, module, menu)
        for c in de:
            key = _key(module, c["用例标题"])
            if key in titles:
                continue
            titles.add(key)
            added.append(c)
            if key.startswith("T-xx"):
                t_start += 1
        stats["dim"] = stats.get("dim", 0) + len(de)

        # 阈值边界（trio）：与「本段有没有字段表格」无关——叙述型改动的正文里
        # 往往只有阈值（「≤ 7天」「最长为 72 小时」），没有一行表格。挂在
        # specs 判空之后会被整段跳过，所以放在这里，且只补现有用例没覆盖的取值。
        from core.generator import threshold_matrix
        th_cases, th_stat = threshold_matrix.build(
            body, module, menu, plan, cases + added, trio_done)
        for c in th_cases:
            key = _key(module, c["用例标题"])
            if key in titles:
                continue
            titles.add(key)
            added.append(c)
            if key.startswith("T-xx"):
                t_start += 1
        stats["thresholds"] = stats.get("thresholds", 0) + th_stat["thresholds"]
        stats["trio_full"] = stats.get("trio_full", 0) + th_stat["full"]
        stats["trio_added"] = stats.get("trio_added", 0) + th_stat["added"]
        stats["trio_pending"] = stats.get("trio_pending", 0) + th_stat["pending"]
        if th_cases:
            stats.setdefault("trio_notes", []).append(
                threshold_matrix.summary(th_stat))

        # 功能点表格 → 呈现类用例（末枝至少一条）。这类行没有任何字段规格
        # （没有必填/长度/枚举），字段矩阵与阈值矩阵都不管它，实测本次需求
        # 9 个功能块里 4 个整块 0 条用例。**必须放在下面 specs 判空之前**：
        # `if not specs and not gaps: continue` 会把整段跳过，这层就永不执行。
        from core.generator import scene_matrix
        sc_cases, sc_stat = scene_matrix.build(body, module, menu, cases + added)
        n_scene = 0
        for c in sc_cases:
            key = _key(module, c["用例标题"])
            if key in titles:
                continue
            # 同一模块内「断言内容完全相同」的呈现用例只留第一条（2026-11-06）：
            # 需求常把同一组字段写在两个小节下（「查询结果列表：甲、乙、丙」与
            # 「标题区：甲、乙、丙」），按标题去重挡不住——标题不同、断言一字
            # 不差。交付稿实测 2 条完全重复，评审一眼看出是凑数。
            # 签名取预期里**引号内的名字集合**，不取句子本身：同一组字段写成表格
            # 是「共 N 列」、写成标题区是「共 N 项」，句子不同而测的是同一件事
            # （2026-11-06 实测两句话术各出一条，评审判成凑数）。
            # 名字要滤掉 ``「--」`` 这类占位符，否则同一组字段只因一句「未显示为「--」」
            # 就签名不同，去重形同虚设（2026-11-06 实测）。
            _names = [n for n in re.findall(r"「([^」]{1,20})」", c.get("预期结果") or "")
                      if re.search(r"[\u4e00-\u9fa5A-Za-z]{2}", n)]
            sig = f"{module}|" + ",".join(sorted(set(_names)))
            if sig in scene_sigs:
                stats["scene_dup"] = stats.get("scene_dup", 0) + 1
                continue
            scene_sigs.add(sig)
            titles.add(key)
            added.append(c)
            n_scene += 1
        stats["scene_rows"] = stats.get("scene_rows", 0) + sc_stat["rows"]
        stats["scene_items"] = stats.get("scene_items", 0) + sc_stat["items"]
        stats["scene_added"] = stats.get("scene_added", 0) + n_scene
        if n_scene:
            stats.setdefault("scene_notes", []).append(scene_matrix.summary(sc_stat))

        gaps: list[dict] = []
        specs = extract(body, gaps)
        if not specs and not gaps:
            # 表头不是认识的字段表、正文也没抽出约束时，这一章在这里静默消失——
            # 交付物上看不出「这章没有字段用例」。留一条记录，别让缺口隐形。
            stats.setdefault("skipped", []).append(title)
            continue
        stats["sections"] += 1
        stats["specs"] += len(specs)
        if title:
            stats["chapters"].append(title)
        # 有约束但没写明字段名的行：不再产「该字段-…」假用例（标题里带占位符，
        # 评审一眼打回），改产一条待澄清，由产品补字段名。
        for g in gaps:
            if g.get("tiers"):
                # 分档规格（同一字段一行写多个长度上限）：字段名是写明的，缺的是
                # 各档适用条件——不能按「没落到具体字段」报，更不能猜档出边界用例
                # （2026-11-14 实测：抽单值吞掉一档、按单值出用例又对另一档不成立，
                # 两条口径互相打脸被评审抓住）。
                c = _pending(
                    g.get("name") or "（未写明字段名）",
                    f"「{g['body'][:60]}」同一字段写了多档长度上限"
                    f"（{ '、'.join(str(n) for n in g['tiers']) }），各档适用条件"
                    f"与超限提示需产品明确，暂不生成边界用例",
                    module, menu,
                    f"分档上限口径：{(g.get('name') or g['body'])[:18]}")
            else:
                c = _pending(
                    "（未写明字段名）",
                    f"正文写了「{g['body'][:60]}」，但没落到具体字段："
                    f"定位不到输入项，需产品补字段名与所在位置",
                    module, menu, f"口径未落到具体字段：{g['body'][:24]}")
            key = _key(module, c["用例标题"])
            if key in titles:
                continue
            titles.add(key)
            added.append(c)
            t_start += 1
        stats["gaps"] = stats.get("gaps", 0) + len(gaps)
        # 动作词从**本段原文**推导（不写死【保存】）：查表页面点不到保存按钮，
        # 写死它会产出 30% 事实性错误的用例（2026-11-03 真机评估）。
        fresh, t_start = build_cases(specs, module, menu, t_start, plan)
        for c in fresh:
            key = _key(module, c["用例标题"])
            if key in titles:
                continue
            titles.add(key)
            added.append(c)
        # 字段之间/操作序列之间的三类缺口（查询组合、状态流转、跨字段关联）：
        # 单字段矩阵管不到，单独一层展开；同样只补标题没出现过的。
        from core.generator import matrix_ext
        ext = matrix_ext.build(body, specs, module, menu, plan)
        for c in ext:
            key = _key(module, c["用例标题"])
            if key in titles:
                continue
            titles.add(key)
            added.append(c)
            if key.startswith("T-xx"):
                t_start += 1
        stats["added"] = len(added)
        stats["ext"] = stats.get("ext", 0) + len(ext)
    stats["added"] = len(added)
    return added, stats
