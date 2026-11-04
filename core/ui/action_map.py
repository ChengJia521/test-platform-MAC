"""动作词 → 翻译规则的映射表：正则/词表常量 + 各动作的模板函数 + 分发表。

从 action_patterns.py 拆出（单文件 ≤300 行的约定）：本模块只承载数据与
每个动作的翻译规则（切页签/导出/双击/右键/悬浮/滚动/框选/拖动/缩放/回放/
勾选/地图/查看），翻译入口 `translate()` 留在 action_patterns.py——对外
签名不变，调用方（step_patterns）零改动。

命中返回 (语句行, 剩余片段)，否则 None 交回上层链式翻译。只产真实 playwright
语句、不留「# TODO 手工补充」：定位器拿不准就补「# refine locator」这类说明——
丢掉动作会让用例看着通过、其实什么都没测。
"""

from __future__ import annotations

import re

from core.ui import selectors as _sel
from core.ui.action_lexicon import (_CN_NUM, _KEEP_VERBS, _NAME,  # noqa: F401
                                    _PLATE_IN_STEP, _after, _count, _names,
                                    _noisy, _one_name, _ordinal, _q, _rest)
# 地图/拖动/缩放/回放/勾选单独一册（改画布类规则不用碰点击族）
from core.ui.action_map_visual import (_MAP_BOX, _check, _drag, _map,  # noqa: F401
                                        _playback, _zoom)
def _tab(s: str):
    """切换至「历史轨迹」页签 / 切Tab到历史轨迹 / 点击「历史轨迹」标签页。

    元素词连 `table` 一起认：只写 Tab|tab 时「切换至「历史轨迹」table，输入X」
    会把 table 里的 tab 吃掉、剩个「le，」，后半句的输入动作就丢了。
    """
    tab = r"\s*(?:页签|标签页|标签|table|Table|Tab|tab)"
    m = (re.search(rf"(?:切换|切至|切到)(?:至|到)?\s*{_NAME}{tab}", s)
         or re.search(rf"切\s*(?:Tab|tab)\s*(?:至|到)?\s*{_NAME}", s)
         or re.search(rf"(?:点击|点开|点选)\s*{tab}\s*{_NAME}", s)
         or re.search(rf"(?:点击|点开|点选)\s*{_NAME}{tab}", s))
    if not m:      # 不带引号：「切换至历史轨迹标签页」「切Tab到实时位置」
        # 备选词顺序有讲究：table 必须排在 tab 之前，否则「…table」会被 tab
        # 先吃掉、尾巴剩个「le，」——后半句的动作就丢了。
        m = (re.search(r"(?:切换|切至|切到)(?:至|到)?\s*([^\s，。；、]{2,12}?)\s*"
                       r"(?:页签|标签页|标签|table|Table|Tab|tab)", s)
             or re.search(r"切\s*(?:Tab|tab)\s*(?:至|到)?\s*([^\s，。；、]{2,12})", s))
    if not m:
        return None
    name = _one_name(m.group(1))
    if _noisy(name) or len(name) < 2:
        return None
    # 切页签 = 换上下文：后面这些字段要按「历史轨迹」查表。漏了这一步，「停车时长
    # 阈值（分钟）」只能判成普通未命中，说不清是「页面没有」还是「步骤没切 tab」。
    _sel.note_click(name, "tab")
    # _click_named：先按 role=tab，再退到文案/ title —— 后台的页签常是 div/li。
    return [f'    _click_named(page, {_q(name)})'], _rest(_after(s, m))


# ------------------------------------------------------------------ 导出
def _export(s: str):
    """导出查询结果 → expect_download 骨架（按钮名取引号段，缺省「导出」）。

    名字抽取两个坑（2026-10-28 真机）：①「点击【导出数据】」里按钮名带「数据」，
    以前按「以导出结尾」过滤就把它丢掉，退化成 `name="数据】"`；②「发起导出任务后
    不关闭页面」这种**叙述句**没有按钮，旧正则把「后不关闭页面」当成了按钮名。
    现在：引号段里**含**「导出」的优先；兜底捕获到「后/并/再/任务…」就退回「导出」。
    """
    if "导出" not in s:
        return None
    # 「查看【导出】按钮是否可用/是否置灰」是**断言**：翻成 expect_download 会真的
    # 触发一次下载（还顺带把文件存到工作目录），断言层再也没机会判。
    if re.search(r"状态|置灰|是否可|能否|不可用", s):
        return None
    # 「查看…【X】按钮/入口」（2026-11-02 真机：某结果列表页查看【X导出X】按钮，
    # 被本函数抢走翻成 expect_download，真触发一次导出并白等 120s 后用例拖死）
    # 同样是断言：整句没有点击/发起/提交类动作动词时，用户语义是「看它存在不存在」，
    # 翻成点击导出会真触发一次导出任务/下载，断言层再也没机会判。有动作动词的句子
    # 不受影响（见下方 _export 的动作分支）。
    if re.search(r"查看|检查", s) and \
            not re.search(r"点击|按下|发起|提交|选择|下载|导出数据|开始导出", s.replace("查看", "").replace("检查", "")):
        return None
    names = [x for x in _names(s) if "导出" in x] or \
            [x for x in _names(s) if not _noisy(x)]
    name = names[-1] if names else ""
    if not name:
        m = re.search(r"导出\s*([^\s，。；、【】「」]{1,10})", s)
        cand = (m.group(1) if m else "").strip()
        if not cand or _noisy(cand) or re.match(r"[后并再且]", cand) \
                or "任务" in cand or "页面" in cand:
            cand = ""
        name = ("导出" + cand) if cand else "导出"
    i = s.index("导出") + 2
    # 入口在**明细弹窗**里时先点开弹窗（2026-10-29 真机快照证据：轨迹概要区的
    # 停车次数/轨迹点数量各有一个「查看明细」，弹窗标题「停留明细」，弹窗右上角
    # 才是【导出数据】，轨迹概要区本身没有导出按钮 —— #87/#88 一直失败在这里）。
    # 锚点取步骤里写明的统计标签，没写按「轨迹」语义退到「轨迹点数量」（轨迹数据）。
    gate: list[str] = []
    if re.search(r"概要区|停车次数|轨迹点", s):
        anchor = "轨迹点数量"
        if "停车次数" in s or "停留" in s:
            anchor = "停车次数"
        gate = [f'    _click_near(page, {_q(anchor)}, "查看明细")'
                f'  # 导出入口在明细弹窗里，先按「{anchor}」就近点开',
                '    page.wait_for_timeout(1500)  # 等弹窗渲染']
        # 明细弹窗里的导出是**异步任务**：点完只提交任务，不落 download 事件，
        # 文件稍后出现在「下载中心」（2026-10-29 探针：点完再开下载中心，顶部多出
        # 「云F03786D停留信息_查询范围…csv」）。用 expect_download 会白等 120s
        # ——run 183130 test_06/test_07 实测。
        return gate + [f'    _click_named(page, {_q(name)})  # 异步导出任务：'
                       '提交后到下载记录面板查看，不触发 download 事件'], s[i:]
    # 直接下载要有**明示**（下载至本地/下载并打开/另存为…）才用 expect_download；
    # 否则一律按**异步导出任务**处理：点完只提交任务，文件稍后出现在下载记录里。
    # 证据：2026-10-29 明细弹窗探针 + 2026-11-02 详情面板实测（点【导出数据】
    # 后 120s 无 download 事件，run 151841）——两处语境的导出按钮都是任务制。
    if re.search(r"下载(?:至|到)本地|下载并|另存为|保存到本地|下载文件", s):
        # timeout 拉满 120s：目标按钮可能要先走完主链 45s 预算 + 图标开闸
        # （卡片→地图详情视图→返回图标→回主页）才出现，默认 30s 会先死。
        return gate + ['    with page.expect_download(timeout=120000) as _dl:',
                       f'        _click_named(page, {_q(name)})',
                       '    _dl.value.save_as("导出结果.xlsx")  # 保存路径按需调整'], s[i:]
    return gate + [f'    _click_named(page, {_q(name)})  # 异步导出任务：'
                   '提交后到下载记录面板查看，不触发 download 事件'], s[i:]


# ------------------------------------------------------------------ 鼠标动作
def _double_click(s: str):
    m = re.search(rf"双击\s*{_NAME}", s)
    if not m:
        m = re.search(r"双击\s*(?:地图|按钮|图标|卡片|列表|行|区域|点位)?\s*"
                      r"([^\s，。；、]{1,12})", s)
    if not m:
        return None
    name = m.group(1).strip()
    if _noisy(name):
        return None
    if name in ("地图", "地图区域", "区域"):
        return ['    page.mouse.dblclick(640, 360)  # 双击地图中心'], _rest(_after(s, m))
    return [f'    _ready(page.get_by_text({_q(name)}).first).dblclick()'], _rest(_after(s, m))


def _right_click(s: str):
    m = re.search(rf"(?:右键|右击|鼠标右键)\s*(?:点击)?\s*{_NAME}", s)
    if not m:
        return None
    name = m.group(1).strip()
    if _noisy(name):
        return None
    return [f'    _ready(page.get_by_text({_q(name)}).first).click(button="right")'], _rest(_after(s, m))


def _hover(s: str):
    m = re.search(rf"(?:悬浮|悬停|鼠标移到|鼠标移入|移入)\s*(?:至|到|在|于)?\s*{_NAME}", s)
    if not m:
        # 裸写法：「将鼠标悬浮至结果列表上方」——「上方/上」是方位词不是名字，
        # 剥掉后取动词后的对象名（引号形态已在上面命中）。
        m = re.search(r"(?:悬浮|悬停|鼠标移到|鼠标移入|移入)\s*(?:至|到|在|于)?\s*"
                      r"([^\s，。；、「」]{2,14}?)(?:上方|上)(?=[，。；]|$)", s)
    if not m:
        return None
    name = m.group(1).strip()
    if _noisy(name):
        return None
    return [f'    page.get_by_text({_q(name)}).first.hover()'], ""


def _scroll(s: str):
    m = re.search(rf"(?:滚动|下滑|上滑)(?:页面)?(?:至|到)\s*{_NAME}", s)
    if m and not _noisy(m.group(1)):
        return [f'    page.get_by_text({_q(m.group(1))}).first'
                f'.scroll_into_view_if_needed()'], _after(s, m)
    if not re.search(r"滚动|滚轮|下滑|上滑", s):
        return None
    if re.search(r"底部|向下|下滑|下滚|往下", s):
        dy = 2000
    elif re.search(r"顶部|向上|上滑|上滚|往上", s):
        dy = -2000
    else:
        dy = 600
    return [f"    page.mouse.wheel(0, {dy})",
            "    page.wait_for_timeout(300)  # 等滚动后的懒加载内容"], ""


def _marquee(s: str):
    """框选地图/区域：按下-拖动-松开，选中的范围由业务弹层体现。

    只认真正的「框选」，不认「下拉框选择蓝色」——「框选」是「下拉框」+「选择」
    拼出来的，以前会把整句字段动作吃成一段地图拖拽（2026-10-27 实测）。
    """
    m = re.search(r"(?<![下拉文输单复])框选", s)
    if not m:
        return None
    i = m.end()
    return ['    page.mouse.move(400, 300)',
            '    page.mouse.down()',
            '    page.mouse.move(800, 600, steps=10)',
            '    page.mouse.up()  # 框选区域'], s[i:]


def _card(s: str):
    """「(选中|点击)…结果卡片」→ 点结果列表页的卡片进该车结果详情页。

    真相（probe_stage7b）：结果列表页的卡片是「车牌号 颜色 定位时间」文本行，
    没有独立可点 class。写明车牌（如「选中云F07017D的结果卡片」）就点那辆车；
    「选中任一车辆的结果卡片」按车牌文本点首行（_click_first_card）。
    必须带动作词（选中/点击）才认：「查看页面标题与结果卡片内容」是纯查看，
    点了卡片会跳进详情页，后面的断言全落在错误的页面上（test_57 步骤03）。
    """
    if not re.search(r"(?:选中|点击|单击|点选)[^，。；]*果卡片", s):
        return None
    m = _PLATE_IN_STEP.search(s)
    if m:
        return [f'    _click_named(page, {_q(m.group(0))})'], ""
    return ['    _click_first_card(page)  # 任一车辆的结果卡片：按车牌文本点首行'], ""


# ------------------------------------------------------------------ 查看类收尾
_BUTTONISH = ("查看", "明细", "详情", "结果", "入口", "按钮", "操作")
# 「点击停车次数旁的【查看明细】」：锚点 = 按钮所属的那块统计标签。
# 结果区里同名按钮不止一个（轨迹点数量 612 查看明细 / 停车次数 8 查看明细，
# 2026-10-29 真机探针实测），必须按锚点就近点，否则 strict 模式直接报 2 个元素。
_ANCHOR = re.compile(r"([^，,。；;：:\s「」『』【】\"']{2,12})\s*旁(?:边)?的?\s*$")
# 「点击「轨迹点数量」旁【查看明细】」：锚点本身带引号（排除字符里含「」，上面的
# 正则匹配不到）→ 单独收一条，否则锚点空、退化成「两处同名按钮取第一个」
# （2026-10-29 全量 test_84 实测：`_click_named("查看明细")` 命中 2 个直接失败）。
_ANCHOR_Q = re.compile(r"[「『]([^」』]{2,12})[」』]\s*旁")
# 锚点前的**区域名**要剥掉：步骤写「点击轨迹概要区停车次数旁【查看明细】」，
# 真页面上的标签只有「停车次数」——带区域名去查 XPath 必然全灭，白等 16s 后再
# 退几何就近（`bounding_box` 用默认 30s 找不存在的文本），预算直接烧光，
# 最后一步定位只剩 1ms（2026-10-29 收官 run 182256 test_05/#85 步骤 02 实测）。
_REGION = re.compile(r"^.{0,6}?(?:概要区|详情区|结果区|列表区|内容区|统计区|区域"
                     r"|页面|弹窗|面板|区块)")


def _anchor(prefix: str) -> str:
    """前缀里的「X旁的」取 X；没有返回空串。"""
    m = _ANCHOR.search(str(prefix or "")) or _ANCHOR_Q.search(str(prefix or ""))
    if not m:
        return ""
    name = re.sub(r"^(?:点击|点开|点选|查看|找到|在|把|将)+", "", m.group(1).strip())
    name = _REGION.sub("", name).strip()
    return name if len(name) >= 2 and not _noisy(name) else ""


def _view(s: str):
    """「查看…【查看明细】入口」→ 点按钮；「查看页签区域」→ 断言页签可见。"""
    if "查看" not in s:
        return None
    # 「查看【查看结果】按钮状态」「查看…是否置灰」是**断言**，不是点击：
    # 翻成点击会把按钮点下去（全异常场景下它本来就该禁用），断言必然报「禁用态」
    # ——真机 2026-10-29 test_50 实测。交给断言层按预期原文翻。
    if re.search(r"状态|置灰|是否可|能否|不可用", s):
        return None
    for m in re.finditer(_NAME, s):
        name = m.group(1).strip()
        if any(w in name for w in ("页面", "页签", "标签页")):
            continue
        if not any(w in name for w in _BUTTONISH):   # 只有按钮样子的名字才点
            continue
        tail = s[m.end():m.end() + 3]
        if "页面" in tail or "页的" in tail:          # 「查看[车辆查询]页面」是页面名
            continue
        anchor = _anchor(s[:m.start()])
        if anchor:
            return [f'    _click_near(page, {_q(anchor)}, {_q(name)})'
                    f'  # 同名按钮多处：按「{anchor}」就近（另有轨迹点数量旁一个）'], \
                _rest(s[m.end():])
        # 必须走 `_click_named`：裸 get_by_role 是**严格**定位，同名两处时取第一个
        # （被「查询结果反馈」弹窗盖住的上传面板里那个，恒为禁用态）→ 9 个实例
        # 报「目标已可见但处于禁用态」（真机 2026-10-29 子集实证）。
        # `_click_named` 内部的 `_vis_first` 会在可见候选里优先挑可用的那个。
        return [f'    _click_named(page, {_q(name)})'], _rest(s[m.end():])
    if re.search(r"页签|标签页", s):
        return ['    expect(page.get_by_role("tab").first).to_be_visible()'
                "  # 页签区域可见"], ""
    return None


# ------------------------------------------------------------------ 视口
def _resize(s: str):
    """「将浏览器窗口调整为1920×1080」→ set_viewport_size。

    响应式布局类用例的通用入口：只认「浏览器窗口」这个语言模式（ W×H 数字），
    分辨率数值来自步骤本身，不预设任何项目的常用值。
    """
    m = re.search(r"将浏览器窗口(?:大小)?(?:调整|设置)为\s*(\d{3,4})\s*[×xX*]\s*(\d{3,4})", s)
    if not m:
        return None
    w, h = m.group(1), m.group(2)
    return [f'    page.set_viewport_size({{"width": {w}, "height": {h}}})'], \
        _rest(s[m.end():])


# 动作词 → 翻译规则的分发表：translate() 按序试，先命中先用。
_HANDLERS = (_tab, _card, _export, _double_click, _right_click, _hover, _scroll,
             _marquee, _drag, _zoom, _playback, _check, _map, _view, _resize)
