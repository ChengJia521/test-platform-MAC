"""用例首步落在「要先查一次才有的页面」时，补一段前置导航。

病史（2026-10-29 收官）：#87/#88 的首步是「在轨迹查询详情页轨迹概要区点击
【导出数据】」，用例的「前置条件」列是空的——没写怎么到那个页面。生成的脚本
从首页直接点【导出数据】，整条断在第 1 步，看起来像功能缺失（真机 run
20261029-175105 test_19/test_20 的失败文案就是这个）。

规则（全部可解释，不猜）：
- 目标容器：首步文本里出现「X详情页 / X结果列表页 / 轨迹概要区 / 详情视图」；
- 页签：用例（标题+步骤+预期）提到「轨迹/历史」且没提「实时」→ 历史轨迹，
  否则用默认页签（默认就是实时位置，不必点）；
- 车牌：优先取用例正文里写明的车牌；正文没写才用项目前置配置里的默认牌；
- 查询按钮：页签不同按钮不同——历史轨迹是【查询】，实时位置是 🔍（语义名「搜索」）；
- **只在首步没有任何导航动词时补**：用例自己写了「进入/打开/切换到」就绝不重复。

前置配置真源：`data/projects/<项目>/config/precondition.json`
    {"key_field": "车牌号", "key_value": "云F03786D",
     "query_button": "查询", "wait_ms": 8000}
`key_field` 是**查询键的控件名**、`key_value` 是环境里确有其数据的键值——两者都是
项目事实，必须由人配置；平台不猜控件名（换个领域就是订单号/交易号/手机号）。
`plate` 是 `key_value` 的历史别名，保留读取只为存量项目不改文件也能跑。
缺文件/坏文件 → 只补「切页签」这种零信息量的动作，其余留 TODO，不臆造键值。
"""

from __future__ import annotations

import json
import os
import re

__all__ = ["plate_of", "load", "lines", "batch_lines", "page_lines"]

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# 需要「先查一次」才出现的容器。顺序即优先级（先长词）。
_CONTAINER = re.compile(
    r"结果列表页|结果详情页|查询结果详情|轨迹详情|详情视图|轨迹概要区|详情页")
# 首步已经自己写了导航 → 不补。
_NAV_WORD = re.compile(r"进入|打开|切换|点开|跳转|访问|前往|回到|返回")
# 车牌：省简称 + 字母 + 4~6 位（与 locator_click._PLATE_TEXT_RE 同口径）。
_PLATE = re.compile(r"[\u4e00-\u9fa5][A-Z][A-Z0-9]{4,6}")
# 「实时」出现即视为实时位置上下文，不切历史轨迹。
_REALTIME = re.compile(r"实时位置|实时定位|实时轨迹")
_HISTORY = re.compile(r"历史轨迹|轨迹概要|轨迹详情|轨迹数据|停留点")

_DEFAULTS = {"key_field": "", "key_value": "", "plate": "",
             "query_button": "", "wait_ms": 8000}


def load(project: str) -> dict:
    """读项目前置配置（缺失/坏文件 → 空配置，绝不阻断生成）。

    路径走 core/project_config.py（config/ 优先，遗留 data/ 兜底）。
    """
    got = dict(_DEFAULTS)
    try:
        from core import project_config as _pc
        data = _pc.load(project, "precondition.json", None, cache=False)
        # scope 见 project_config.path：项目级配置不回退全局，避免分层重复
    except Exception:                     # noqa: BLE001 配置坏不当阻断
        data = None
    if isinstance(data, dict):
        got.update({k: v for k, v in data.items() if k in _DEFAULTS})
    return got


def plate_of(case: dict) -> str:
    """用例正文里写明的车牌（步骤优先，其次预期）；没有返回空串。"""
    for key in ("测试步骤", "预期结果"):
        m = _PLATE.search(str(case.get(key) or ""))
        if m:
            return m.group(0)
    return ""


def _tab_of(case: dict) -> str:
    text = "%s %s %s" % (case.get("用例标题") or "", case.get("测试步骤") or "",
                         case.get("预期结果") or "")
    if _REALTIME.search(text):
        return ""
    return "历史轨迹" if _HISTORY.search(text) else ""


# ---------------------------------------------------- 批量结果列表页（中间状态）
# 「前置条件：历史轨迹结果列表页查询成功车辆不少于6辆」这类用例**一个导航步骤都没有**
# （真机 run 20261029-201017 test_05：首步「勾选5辆车的显隐开关」直接落在列表页上，
# 生成的脚本从首页点开关，`div.u-switch` 一个可见的都没有 → 15s 空转）。
# 平台不可能凭空造出「已查询成功」的中间态，只能把主流程跑一遍：
# 上传正向模板 → 开始校验 → 开始查询 → 查看结果。用的都是脚本里已有的 helper。
_LIST_WORD = re.compile(r"结果列表")
_FEED_WORD = re.compile(r"上传|开始校验|开始查询|查看结果")


def batch_lines(case: dict, project: str) -> list[str]:
    """用例从「批量结果列表页」开始且自己没走主流程 → 补一段 golden path。

    不加「必须出现批量二字」的闸：本项目真机的批量流程前缀也不写「批量」
    （实测 test_60 就一个字没有，加了闸当场失效）。真正的护栏是下面这一步——
    项目 `data/` 下没有对应正向模板时只补一行 TODO，不放任何动作，所以换域
    项目即使误判也只会多一行提示，不会点到不存在的按钮。
    """
    text = "%s %s %s" % (case.get("用例标题") or "", case.get("前置条件") or "",
                         case.get("测试步骤") or "")
    if not _LIST_WORD.search(text):
        return []
    if _FEED_WORD.search(str(case.get("测试步骤") or "")):
        return []                       # 用例自己写了上传/查询，别抢
    tab = "" if _REALTIME.search(text) else ("历史轨迹" if _HISTORY.search(text) else "")
    tab = tab or "实时位置"
    from core.ui.data_files import _quote as _qte
    from core.ui.data_files import scan_files as _scan
    files = [f for f in _scan(project) if tab in f and "正向" in f]
    # 黄金路径要的是**最简正向模板**：同场景多模板时（如「阈值边界值5与10000-正向」），
    # 名字最短的就是基础模板；装饰词多的模板是给特定边界用例的，不该当公共前置
    # （2026-11-02：新增边界模板后 files[0] 按名排序抢走黄金路径，实测 stage9）。
    files.sort(key=len)
    head = ["    # 前置流程（用例从「%s结果列表页」开始，见 core/ui/nav_prelude.py）" % tab]
    if not files:
        return head + ['    # TODO: 项目 data/ 下没有「%s + 正向」模板，'
                       "主流程补不了（补数据文件后自动生效）" % tab]
    return head + [
        f'    _upload(page, os.path.join(_data_dir(), {_qte(files[0])}), {tab!r})',
        '    _click_named(page, "开始校验")',
        '    expect(page.get_by_text("数据校验")).to_be_visible(timeout=15000)',
        '    _click_named(page, "开始查询")',
        '    expect(page.get_by_text("查询结果反馈")).to_be_visible(timeout=180000)',
        '    _click_named(page, "查看结果")',
        '    page.wait_for_timeout(3000)  # 等结果列表渲染',
    ]


# 无鉴权类用例（未登录/会话过期）：目标态是「被踢回登录页」，当前会话带着登录态，
# 补进页导航只会把场景前提破坏掉，必须原样留给执行层跳过。
_NOAUTH = re.compile(r"未登录|未登陆|登出|退出登录|会话过期|登录态失效")
# 「页面菜单」列的层级分隔符：`>` 之外还有连字符/斜杠（真机用例常用连字符分层）。
_MENU_SEP = re.compile(r"[>＞→/／｜|－—-]+")
# 用例自己写了导航（进入/打开…）→ 交给步骤翻译器，别重复补。
_HAS_NAV = re.compile(r"进入|打开|切换|跳转|访问|前往|回到")
# 「打开下载记录列表」这类**没有引号**的导航句：步骤翻译器只认引号里的目标名，
# 解析不出就落 TODO，页面永远没打开。单级「页面菜单」时用这一列兜底。
_NAMED_NAV = re.compile(r"(?:打开|进入|切换到|跳转至|前往|访问)\s*[^「」『』【】]{1,20}?"
                        r"(?:列表|页面|页|面板)")


def page_lines(case: dict, project: str = "") -> list[str]:
    """按「页面菜单」列补一条进页导航（`系统管理 > 用户管理` → `_nav_menu`）。

    病史（2026-11-13 冷链真机）：用例的「页面菜单」写明目标页，但步骤本身不含
    「进入/打开」字样（前置条件默认已在页面上），生成的脚本只 `_goto` 到首页，
    于是「姓名 / 手机号码 / 所属部门」全在首页上找 → 20 条全败在首步。

    规则（不猜，全部来自用例列）：
    - 页面菜单按 `_MENU_SEP` 切分，取最后两级（一级菜单 + 叶子）；只有一级时不补；
    - 用例步骤/标题自己写了「进入/打开该页」→ 交给步骤翻译器，不重复；
    - 未登录/会话过期类不补（目标态就是被踢回登录页，补了反而破坏前提）。

    分隔符不只 `>`（2026-11-15 真机）：同一批用例的「页面菜单」列实测全用
    连字符分层（`一级-二级-叶子`），只认 `>` 会切成一段 → 判成「单级不补」，
    93 条用例的进页导航整条丢掉，脚本停在默认首页找目标字段，20 余条全败在首步。
    `_nav_menu` 本身能处理名字里的连字符（精确匹配落空时取最后一段），多切
    一级只是多给一个候选，不会点错。
    """
    menu = str(case.get("页面菜单") or "").strip()
    parts = [p.strip() for p in _MENU_SEP.split(menu) if p.strip()]
    text = "%s %s" % (case.get("用例标题") or "", case.get("测试步骤") or "")
    if not parts or _NOAUTH.search(text):
        return []
    if len(parts) < 2:
        # 单级页面名（「导出中心」）：步骤写「打开下载记录列表」这种翻译器解析不出
        # 目标名的句子时，按这一列的名字点一次——页面名本身可点（页头/菜单都行），
        # 比留在 TODO 强。用例自己把页面名写进步骤（_leaf_in_text）就不重复点。
        # 2026-11-17 真机：导出中心页头按钮就是入口，点一次即到 /exportCenter。
        if not _NAMED_NAV.search(text) or parts[0] in text:
            return []
        return ['    _click_named(page, %r)  # 前置导航：按「页面菜单」单级页面名进页'
                '（core/ui/nav_prelude.py）' % parts[0]]
    if _NOAUTH.search(text):
        return []
    leaf, top = parts[-1], parts[-2]
    if leaf and leaf in text and _HAS_NAV.search(text):
        return []
    # 路由表里有这个页面 → 深链直达，别去点菜单。
    # 2026-11-17 冷认真机：「个人中心 > 基础信息」的「个人中心」是右上角头像
    # 下拉项、「基础信息」是进页后才渲染的子菜单，_nav_menu 真实点击与事件派发
    # 全落空（整批首步失败）。而 bsk_routes.json 记着 `/userbase/basicInfo`，
    # 侦察本就是 goto 进去采的——深链可达是一手事实。菜单项（如「车辆管理」）
    # 在路由表里查不到，仍走 _nav_menu，行为不变。
    from core.ui import menu_tree as _mt   # 延迟导入：与本模块无环，但省启动开销
    route, tab = _mt.nav_route(project, top, leaf) if project else ("", "")
    if route:
        out = ['    _goto_href(page, %r)  # 前置导航：路由直达（「%s」不在可点'
               '菜单里，见 core/ui/nav_prelude.py）' % (route, leaf)]
        if tab:
            out.append('    _click_named(page, %r)  # 前置导航：路由页内的页签切换'
                       '（nav_alias.json 的 tab 项）' % tab)
        return out
    return ['    _nav_menu(page, %r, %r)  # 前置导航：按「页面菜单」进入目标页'
            '（core/ui/nav_prelude.py）' % (top, leaf)]


def lines(case: dict, first_step: str, project: str) -> list[str]:
    """返回前置导航语句（空列表 = 不需要补）。first_step 传首步原文。"""
    batch = batch_lines(case, project)
    if batch:
        return batch
    step = str(first_step or "")
    if not step or not _CONTAINER.search(step):
        return []
    if _NAV_WORD.search(step):            # 用例自己写了导航，别抢
        return []
    cfg = load(project)
    # 键值优先级：项目前置配置 > 用例正文。配置是「环境里确有数据」的声明，
    # 用例正文里的值可能只出现在预期里（导出文件名示例），拿去查必空 → 详情页
    # 是空的，反而给「缺导出入口」造伪证据。
    value = str(cfg.get("key_value") or "") or str(cfg.get("plate") or "") \
        or plate_of(case)
    field = str(cfg.get("key_field") or "").strip()
    tab = _tab_of(case)
    out = ["    # 前置导航（用例未写怎么到这里，见 core/ui/nav_prelude.py）"]
    if tab:
        out.append(f'    _click_named(page, "{tab}")')
        out.append(f'    page.wait_for_timeout(1500)  # 等页签条件区渲染')
    if not (field and value):
        out.append("    # TODO: 前置配置缺 key_field/key_value（查询键控件名与"
                   "环境里确有的键值），前置查询补不了"
                   "（config/precondition.json）")
        return out
    out.append(f'    _fill(page, "{field}", "{value}")')
    btn = str(cfg.get("query_button") or ("查询" if tab else "搜索"))
    out.append(f'    _click_named(page, "{btn}")  # 发起前置查询')
    out.append(f'    page.wait_for_timeout({int(cfg.get("wait_ms") or 8000)})'
               "  # 等详情页渲染")
    return out
