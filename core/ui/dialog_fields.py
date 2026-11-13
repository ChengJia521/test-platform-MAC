"""弹窗字段规则抽取：只读 HTML，不连浏览器（零业务词，任何项目通用）。

为什么需要：每个弹窗的输入规则都不一样——同一批初始化数据页里，有的手机号
11 位、有的身份证 18 位、有的车牌 20 位、有的只能从下拉里选、有的是上传。
执行层以前只会「按字段名找 input 写值」，于是：
① 下拉/日期/单选控件根本填不进去；② 超长或格式不合规的值写下去，保存时被
弹窗拦下，而执行层只读 body、读不出那条校验提示，最后报「填值未生效」或
「需人工」，看着像用例的错，其实是执行层不懂字段规则。

抽取只认跨框架形态（form-item 容器 + label + 控件属性 / ARIA），不认业务词：
字段名照 HTML 抄，规则照属性抄，抽不到就留空——**绝不猜**。
"""
from __future__ import annotations

import json
import os
import re

# 表单字段容器：u-ui / Element / Ant / 原生 都是这一套命名（form-item 最常见）。
# 必须排除 `form-item__label` / `form-item__content` 这些**部件**类名，否则一个
# 字段会被切成三块：容器（label 在里面、控件不在）、label 块、content 块——只有
# 容器块才同时含 label 与控件（实测不排除时 22 个字段全判成 unknown）。
_ITEM = re.compile(r'class="[^"]*form[-_]item(?![_-])[^"]*"', re.I)
# 字段名：有的库（u-ui 上传项）用 <div class="u-form-item__label"> 而不是 <label>
_LABEL = re.compile(r'class="[^"]*form[-_]item__label[^"]*"[^>]*>([\s\S]{0,120}?)</(?:label|div)>')
# 标题：弹窗头常见三种类名 + role=heading
_TITLE = re.compile(r'class="[^"]*(?:dialog|modal|drawer)[-_]{1,2}(?:header|title)[^"]*"'
                    r'[^>]*>([\s\S]{0,60}?)</', re.I)
_MAXLEN = re.compile(r'maxlength="(\d+)"', re.I)
_PH = re.compile(r'placeholder="([^"]{0,60})"')
# 上传约束是写在块内说明文字里的（「大小不超过 5MB 格式为 png/jpg」），只能读文本
_SIZE = re.compile(r"不超过\s*(\d+(?:\.\d+)?)\s*(KB|MB|GB)", re.I)
_FMT = re.compile(r"格式为\s*([A-Za-z/、,，\s]{2,30})")
_BTN = re.compile(r'<button[^>]*>([\s\S]{0,30}?)</button>', re.I)
_TAG = re.compile(r"<[^>]+>")


def _text(seg: str) -> str:
    return re.sub(r"\s+", " ", _TAG.sub(" ", seg)).strip()


def _attr(seg: str, name: str, value: str) -> bool:
    """属性是否存在且等于 value，**引号可有可无**。

    为什么不能直接 `'role=combobox' in html`：标准写法是 `role="combobox"`（带
    引号），只有 partially-序列化的 HTML 才不带引号。按无引号匹配会把 Element/Ant
    的下拉、单选组全判成文本/unknown（实测：`role="combobox"` 被判成 text，随后
    执行层往里写值，组件不认、保存时校验失败）。
    """
    return re.search(r'\b%s\s*=\s*["\']?%s' % (name, re.escape(value)), seg, re.I) is not None


def _blocks(html: str) -> list[str]:
    """按 form-item 起点切块（HTML 是字符串，不引 parser 依赖）。

    块尾取「下一个 form-item 起点」，弹窗里每个字段恰好一块；嵌套 form-item
    （罕见）会让内层被切成独立块，宁可多一条也不丢字段。
    """
    starts = [m.start() for m in _ITEM.finditer(html)]
    out = []
    for i, s in enumerate(starts):
        e = starts[i + 1] if i + 1 < len(starts) else min(len(html), s + 4000)
        out.append(html[s:e])
    return out


def _type_of(seg: str) -> str:
    """控件类型。顺序有意义：上传/单选/复选要先于 select——它们的容器里也常
    藏一个 readonly input（选了以后回显用），先判 input 会把它们全算成文本。"""
    low = seg.lower()
    if _attr(seg, "type", "file") or re.search(r'class="[^"]*upload', low):
        return "upload"
    if _attr(seg, "role", "radiogroup") or _attr(seg, "type", "radio"):
        return "radio"
    if _attr(seg, "type", "checkbox") or re.search(r'class="[^"]*checkbox', low):
        return "checkbox"
    if _attr(seg, "role", "combobox") or re.search(r'class="[^"]*(?:select|picker)__wrapper', low):
        return "select"
    if _attr(seg, "role", "switch") or re.search(r'class="[^"]*switch', low):
        return "switch"
    if re.search(r'class="[^"]*date[-_]?picker', low) or _attr(seg, "type", "date"):
        return "date"
    if "<textarea" in low:
        return "textarea"
    if _attr(seg, "type", "number") or re.search(r'class="[^"]*input-number', low):
        return "number"
    if "<input" in low:
        # placeholder 写「请选择」的都是**弹层选值**（日期/级联/树选），值写不进去，
        # 必须点开弹层再选——判成 text 会一直填值失败（实测「注册日期」踩过）。
        if re.search(r'placeholder="请选择', seg):
            return "picker"
        return "text"
    if re.search(r'class="[^"]*tag', low):
        return "tags"
    return "unknown"


def _options(seg: str, name: str = "") -> list[str]:
    """静态选项：单选 label 文本 / 原生 option / 复选框文本。

    下拉选项多为异步渲染，这里通常抽不到（空列表 = 运行期才知道），调用方
    按「动态」处理，不当作「没有选项」。
    """
    out: list[str] = []
    if _attr(seg, "type", "radio") or _attr(seg, "type", "checkbox"):
        # 跳过字段名那个 label（form-item__label），只取选项 label；选项 label 里
        # 套着 input + 图标 span，长度轻松过 60，上限给窄了会一个都匹配不到。
        for m in re.finditer(r'<label(?![^>]*form-item__label)[^>]*>'
                             r'([\s\S]{0,600}?)</label>', seg):
            t = _text(m.group(1))
            if t and t not in out:
                out.append(t)
    for m in re.finditer(r"<option[^>]*>([\s\S]{0,30}?)</option>", seg):
        t = _text(m.group(1))
        if t and t not in out:
            out.append(t)
    # 单选的 label 常把整块（字段名 + 选项）包进去，抽出「状态」这种字段名本身
    # 不是选项；与字段名相同或包含字段名的项一律丢掉。
    if name:
        out = [t for t in out if t != name and name not in t]
    return out[:12]


def field_rules(html: str) -> dict:
    """一份弹窗 HTML → {title, fields:[...], buttons:[...]}。

    单字段结构：name/type/required/maxlength/placeholder/readonly/disabled/
    options/upload(size_mb,formats)。抽不到的项一律缺省，调用方按「未知」处理。
    """
    html = str(html or "")
    fields: list[dict] = []
    for seg in _blocks(html):
        m = _LABEL.search(seg)
        name = _text(m.group(1)).lstrip("*＊").strip() if m else ""
        if not name:
            continue
        if any(f["name"] == name for f in fields):     # 同名字段只留一条
            continue
        low = seg.lower()
        f = {"name": name, "type": _type_of(seg)}
        # 必填：u-ui/Element 用 is-required，Ant 用 required 标记；label 前带星号也认
        cls = re.search(r'class="([^"]{0,200})"', seg)
        if "is-required" in low or "required" in (cls.group(1) if cls else ""):
            f["required"] = True
        raw_lab = _text(m.group(1)) if m else ""
        if raw_lab[:2].find("*") >= 0 or raw_lab[:2].find("＊") >= 0:
            f["required"] = True
        mm = _MAXLEN.search(seg)
        if mm:
            f["maxlength"] = int(mm.group(1))
        ph = _PH.search(seg)
        if ph and ph.group(1).strip():
            f["placeholder"] = ph.group(1).strip()
        # readonly 只对**纯文本类**字段有意义：select 内部那个搜索框天生 readonly，
        # 按块判会把所有下拉都标成「只读」（实测 12 个下拉全被误标）。
        if f["type"] in ("text", "textarea", "number"):
            if re.search(r'\sreadonly[=\s>"]', low):
                f["readonly"] = True
            if re.search(r'\sdisabled[=\s>"]', low):
                f["disabled"] = True
        opts = _options(seg, name)
        if opts:
            f["options"] = opts
        # 上传约束写在说明文字里、且中间夹着 <b> 标签，必须先脱标签再匹配
        plain = _text(seg)
        sz, fmt = _SIZE.search(plain), _FMT.search(plain)
        if sz or fmt:
            up = {}
            if sz:
                up["size_mb"] = round(float(sz.group(1)) /
                                      {"KB": 1024, "MB": 1, "GB": 1024}[sz.group(2).upper()], 2)
            if fmt:
                up["formats"] = [x for x in re.split(r"[/、,，\s]+", fmt.group(1))
                                 if x and x.lower() != "的文件"]
            f["upload"] = up
        fields.append(f)
    title = ""
    mt = _TITLE.search(html)
    if mt:
        title = _text(mt.group(1))[:30]
    buttons = [_text(x) for x in _BTN.findall(html)]
    buttons = [b for b in buttons if b and len(b) <= 6][:6]
    return {"title": title, "fields": fields, "buttons": buttons}


def save_rules(kb: str, fname: str, idx: int, html: str) -> bool:
    """落 `<route>.dialog.<n>.fields.json`，与 HTML 同目录同编号，便于对账。"""
    try:
        data = field_rules(html)
        if not data["fields"]:
            return False
        p = os.path.join(kb, "%s.dialog.%d.fields.json" % (fname, idx))
        with open(p, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=1)
        return True
    except OSError:
        return False


def load_rules(project: str, path: str) -> list[dict]:
    """取某路由所有弹窗的字段规则（执行/造数用）。没有证据返回空列表。"""
    from core.ui import page_evidence as ev, selector_map
    kb = os.path.join(ev.ROOT, selector_map.safe_project(project))
    fname = (str(path or "").strip("/") or "index").replace("/", "-")
    out = []
    try:
        for name in sorted(os.listdir(kb)):
            if name.startswith(fname + ".dialog.") and name.endswith(".fields.json"):
                with open(os.path.join(kb, name), encoding="utf-8") as fh:
                    out.append(json.load(fh))
    except (OSError, ValueError):
        return []
    return out


def limits_for(rules: list[dict], name: str) -> dict:
    """按字段名在规则表里查约束（同名字段取第一条）。查不到返回空 dict。"""
    for d in rules or []:
        for f in d.get("fields") or []:
            if f.get("name") == name:
                return f
    return {}
