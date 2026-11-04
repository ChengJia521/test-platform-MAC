"""生成脚本「映射表查询/可见优先/结构定位」的常量块（从 locator_blocks 拆出）。

sel_* 系列只做「查表与候选构建」：_sel_table/_sel_norm/_sel_get 查映射表，
_sel_field_locator 把条目变成真实定位器（每个候选都复核 count+可见），
_loc_names 派生候选写法（「车牌号」→「车牌」），_vis_first 同名多命中时取可见的。
与 _field/_click_named（locator_blocks）同处一个脚本命名空间，互相直接调用。
"""

TABLE_HELPERS = '''
_FIELD_SUFFIXES = ("输入框", "文本框", "搜索框", "查询框", "下拉框", "下拉列表",
                   "选择框", "下拉", "字段", "栏", "框")
# 映射表里哪些 role 属于「填得进 / 选得动」：同名菜单项绝不能拿来当输入框。
# 「填文字」和「选下拉」分开认：真实页面上「车牌颜色」和「车牌号」共用一个
# form-item label，若不区分类别，选下拉会拿到那个文本框、把选项当车牌号填进去。
_SEL_TEXT_ROLES = ("textbox", "searchbox", "combobox", "spinbutton",
                   # uView 的自定义下拉容器：可点的是 div，内层 input 藏着。
                   # 不进这个集合的话，“车牌颜色”这类字段在断言/填写时一律
                   # 「找不到字段」——2026-10-28 真机 11 条用例的根因。
                   "select-container")
_SEL_PICK_ROLES = ("combobox", "listbox", "select", "select-container")
# 点击时按这个顺序兜底：后台的菜单是 li[role=menuitem]，页签常是 div/li，
# 都不是 role=tab / role=button。
_CLICK_ROLES = ("button", "menuitem", "link", "tab", "option", "checkbox",
                "radio", "switch")


def _sel_table() -> dict:
    """映射表：生成器注入的 SELECTORS 常量（只含本次用到的条目）。

    没有表就返回空 dict —— 全部定位退回下面的猜测链，行为与引入映射表之前一致。
    """
    table = globals().get("SELECTORS")
    return table if isinstance(table, dict) else {}


def _sel_norm(value) -> str:
    """名字归一化：全角括号转半角、去掉引号与空格。

    用例写的是「停车时长阈值（分钟）」，页面 label 却是「停车时长阈值(分钟)」；
    只做精确匹配的话查表必然落空，白白退回猜测链（2026-10-27 实测）。
    """
    text = str(value or "")
    for a, b in (("（", "("), ("）", ")"), ("［", "["), ("］", "]"), ("　", " ")):
        text = text.replace(a, b)
    for ch in "「」『』【】[]\\\\\\"'’‘“” ":
        text = text.replace(ch, "")
    return text.strip()


def _sel_get(name) -> dict:
    """按名字在映射表里取条目：先精确，再按归一化 / label / name 兜一层包含匹配。"""
    table = _sel_table()
    if not table or not str(name or "").strip():
        return {}
    base = str(name).strip().strip("「」『』【】[]\\\\\\"' 　")
    for key in (base,) + tuple(_loc_names(base)):
        got = table.get(key)
        if isinstance(got, dict):
            return got
    want = _sel_norm(name)
    if want:
        for key, got in table.items():
            if not isinstance(got, dict):
                continue
            if want in (_sel_norm(key), _sel_norm(got.get("label")),
                        _sel_norm(got.get("name")),
                        _sel_norm(got.get("placeholder"))):
                return got
    for got in table.values():
        if isinstance(got, dict) and base and base in (
                str(got.get("label") or ""), str(got.get("name") or "")):
            return got
    return {}


def _sel_id_ok(value) -> bool:
    """uView 的动态 id（u-id-5653-35 / u-123-4）每次刷新换前缀，绝不能当定位依据。

    2026-10-27 实测：生成时表里记的是 u-id-8837-35，执行那次页面给的是
    u-id-5653-35，fill 拿着旧 id 干等 30 秒。只信人手写的稳定 id（tab-track）。
    """
    v = str(value or "")
    if not v:
        return False
    if v.startswith("u-id-"):
        return False
    if v.startswith("u-") and v[2:].split("-", 1)[0].isdigit():
        return False
    return True


def _vis_first(loc, strict: bool = False):
    """同名多个时优先取**可见且可用**的那个：后台的「实时位置 / 历史轨迹」两个面板
    同时渲染在 DOM 里，占位符一模一样，.first 很可能拿到隐藏面板里的那个，
    一点就是 30 秒超时。strict=True 时「一个都不可见」算没命中（返回 None）。

    为什么还要看 enabled（2026-10-29 全量实测）：批量查询的「查询结果反馈」弹窗
    浮在上传面板之上，而**两个面板各有一个【查看结果】**——被弹窗盖住的那个仍在
    DOM 里且 is_visible()=True（只是被遮住），又恰好是禁用态（上传前不可点）。
    取第一个可见 → 拿到禁用的那个 → 7 条用例报「目标已可见但处于禁用态」。
    规则：可见候选里**有一个可用**就用它；全都禁用才退回第一个可见的
    （让 `_ready` 报出「禁用态」这个真实原因，不掩盖）。
    """
    try:
        n = loc.count()
    except Exception:
        return None
    if not n:
        return None
    first_vis = None
    for i in range(min(n, 8)):
        el = loc.nth(i)
        try:
            if not el.is_visible():
                continue
        except Exception:
            continue
        if first_vis is None:
            first_vis = el
        try:
            if el.is_enabled():
                return el
        except Exception:                  # 判不了（非表单元素）→ 用第一个可见的
            return first_vis or el
    if first_vis is not None:
        return first_vis
    return None if strict else loc.first


def _sel_frame(page, entry: dict):
    """条目记了 frame（补侦察在 iframe 里抓到的）→ 返回该 Frame，否则返回 page。"""
    name = str((entry or {}).get("frame") or "")
    if not name:
        return page
    try:
        for f in page.frames:
            if f == page.main_frame:
                continue
            url = str(getattr(f, "url", "") or "")
            if name in (url, getattr(f, "name", "")) or (url and (
                    url.endswith(name) or name in url)):
                return f
    except Exception:
        pass
    return page


def _sel_field_locator(page, label, kind: str = "text"):
    """映射表命中字段 → 真实定位器（placeholder → id → role+name → label）。

    侦察记下的是当时实测到的属性，比猜准；但页面随时会改，所以每个候选都先
    count() + is_visible() 复核，不通过就换下一个、最后退回猜测链——不会因为
    表过期或指到隐藏元素而白等 30 秒。
    kind="select" 时只认下拉类角色，避免把同名的文本框当下拉框。
    """
    entry = _sel_get(label)
    if not entry:
        return None
    root = _sel_frame(page, entry)
    role = str(entry.get("role") or "")
    allowed = _SEL_PICK_ROLES if kind == "select" else _SEL_TEXT_ROLES
    if role and role not in allowed:
        return None
    builds = []
    # select-container 是侦察自造的角色（真实 DOM 里没有这个 ARIA role），
    # 只能按记下来的 class 定位：这是「车牌颜色」唯一能点到的入口。
    if role == "select-container" and entry.get("cls"):
        builds.append(lambda: root.locator('[class~="%s"]' % _css_text(entry["cls"])))
    if entry.get("placeholder") and kind != "select":
        builds.append(lambda: root.get_by_placeholder(str(entry["placeholder"])))
    if entry.get("id") and _sel_id_ok(entry["id"]):
        builds.append(lambda: root.locator('[id="%s"]' % _css_text(entry["id"])))
    if role and entry.get("name"):
        builds.append(lambda: root.get_by_role(role, name=str(entry["name"])))
    if entry.get("label"):
        builds.append(lambda: root.get_by_label(str(entry["label"])))
    if not role and kind == "select":
        builds = builds[:1]          # 没记到角色只敢按 id 试，别猜成文本框
    for build in builds:
        try:
            got = _vis_first(build(), strict=True)
            if got is not None:
                return got
        except Exception:
            continue
    return None


def _loc_names(label) -> list:
    """字段名的候选写法：「车牌号」→ 车牌号 / 车牌（页面常写简称）。

    只剥引号与书名号类装饰，**不剥括号**：「停车时长阈值（分钟）」里的
    「（分钟）」是字段名的一部分，剥掉就匹配不到 placeholder 了。
    """
    base = str(label or "").strip().strip("「」『』【】[]\\\\\\"' 　")
    out = [base] if base else []
    for suf in _FIELD_SUFFIXES:
        if base.endswith(suf) and len(base) > len(suf) + 1:
            out.append(base[:-len(suf)])
    for name in list(out):
        if len(name) >= 3 and name[-1] in "号牌码名":
            out.append(name[:-1])
    uniq = []
    for name in out:
        if name and name not in uniq:
            uniq.append(name)
    return uniq


def _css_text(name) -> str:
    """塞进 CSS 属性选择器前去掉引号/反斜杠，避免拼出非法选择器。"""
    return str(name).replace('"', "").replace("'", "").replace("\\\\\\\\", "")
'''
