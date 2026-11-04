"""流量捕获驱动层：真实浏览器打开页面、点按钮、记录网络响应。

与分析/规划分离（V3.2 live-to-openapi 的阶段纪律）：本模块只做「执行」——
消费调用方给定的页面与按钮清单，抓请求，不做页面发现（那是 UI 侦察
`core/ui/recon_*` 的职责，两边共享同一份页面事实，不重复造）。

点击纪律（同 V3.2）：
- 只点**文案唯一**的按钮：同名多个不点（记进 skipped，不点第一个）；
- 登录/取消/关闭/确定/重置/搜索类**不改数据、不产新契约**的动作不点
  （查询/搜索除外时由调用方显式传入）；
- 点击走 Playwright 真实输入管道（组件库不响应合成事件，2026-11-01 实测）。

记录纪律：响应体只留 JSON（其他类型只记状态码）；path 带 query 的拆出
query 参数；会话/口令不落任何记录（头由 page 层自带，不抄进记录）。
"""

from __future__ import annotations

import re
from urllib.parse import urlsplit

# 不点也不记按钮文案（语言模式：通用关闭/重置类动作词）。
_SKIP_BUTTONS = ("登录", "取消", "关闭", "确定", "重置", "退出", "搜索")
_STATIC_RE = re.compile(
    r"\.(?:js|mjs|css|png|jpe?g|gif|svg|ico|woff2?|ttf|eot|map|html?)($|\?)", re.I)
__all__ = ["Recorder", "click_buttons", "fill_triggers"]


class Recorder:
    """挂在一个 page 上收集 JSON 响应（goto 前 attach，离开前 detach）。"""

    def __init__(self, base_host: str = ""):
        self.base_host = base_host
        self.rows: list[dict] = []
        self._on = False

    def attach(self, page) -> None:
        page.on("response", self._handle)
        self._on = True

    def detach(self, page) -> None:
        try:
            page.remove_listener("response", self._handle)
        except Exception:                          # noqa: BLE001
            pass
        self._on = False

    @property
    def active(self) -> bool:
        return self._on

    def _handle(self, resp) -> None:
        try:
            req = resp.request
            url = resp.url
            if _STATIC_RE.search(url):
                return
            host = urlsplit(url).netloc
            if self.base_host and host and host != self.base_host:
                return                             # 别的主机（CDN/统计）不收
            parts = urlsplit(url)
            path = parts.path or "/"
            rec: dict = {"method": req.method.upper(), "path": path,
                         "status": resp.status}
            if parts.query:
                rec["query"] = [kv.split("=", 1)[0]
                                for kv in parts.query.split("&")][:20]
            try:
                body = resp.json()
                if isinstance(body, (dict, list)):
                    rec["resp_json"] = body
            except Exception:                      # noqa: BLE001  非 JSON 只记码
                pass
            try:
                post = req.post_data
                import json as _json
                if post:
                    pj = _json.loads(post)
                    if isinstance(pj, (dict, list)):
                        rec["req_json"] = pj
            except Exception:                      # noqa: BLE001
                pass
            self.rows.append(rec)
        except Exception:                          # noqa: BLE001
            pass


# 定位回退链：button → tab → menuitem → link（与 UI 侦察 _click_named 同思想）。
# 真机取证：业务查询按钮只在某个页签下，默认视图 button role 计数 0——
# 先点同名 tab 切过去，同名 button 才出现。
_ROLE_CHAIN = ("button", "tab", "menuitem", "link")


def _locate(page, text: str):
    """多 role 回退定位；每层都要精确名。get_by_text 不用——它会命中
    无绑定的同名文字（真机取证：点文字零请求）。"""
    for role in _ROLE_CHAIN:
        loc = page.get_by_role(role, name=text)
        n = loc.count()
        if n:
            return loc, n, role
    empty = page.get_by_role("button", name=text)
    return empty, 0, "button"


def _pick_main(loc) -> object | None:
    """同名多个时取可见面积最大的（表单主按钮普遍大于图标按钮）。

    与 V3.2「同名不点」纪律的差异：那是写操作的防误点；这里是只读采集，
    点错的代价是抓不到请求——如实记进 skipped，不静默。
    """
    best, best_area = None, -1
    for i in range(min(loc.count(), 6)):
        el = loc.nth(i)
        try:
            if not el.is_visible():
                continue
            box = el.bounding_box() or {}
            area = (box.get("width") or 0) * (box.get("height") or 0)
            if area > best_area:
                best, best_area = el, area
        except Exception:                      # noqa: BLE001
            continue
    return best if best_area > 0 else None


def click_buttons(page, buttons: list[str], settle,
                  only_roles: tuple = ()) -> dict:
    """按文案点页面元素并等网络稳定，返回 {clicked, skipped}。

    only_roles 非空时只点这些 role（规划分工：第一轮只点 tab 切页——
    真机取证：空表单上点「查询」本身会触发表单重置，fill 必须在
    「任何查询点击」之后、真正点查询之前）。
    settle 是 recon_scan.settle（注入避免循环依赖）。
    """
    clicked: list[str] = []
    skipped: list[str] = []
    for name in buttons or []:
        text = str(name or "").strip()
        if not text or any(s in text for s in _SKIP_BUTTONS):
            continue
        if only_roles:
            hit_role = ""
            for role in _ROLE_CHAIN:
                loc0 = page.get_by_role(role, name=text)
                if loc0.count():
                    hit_role = role
                    break
            if hit_role not in only_roles:
                skipped.append(f"{text}（role={hit_role or '无'}，本轮跳过）")
                continue
        try:
            loc, count, role = _locate(page, text)
        except Exception:                          # noqa: BLE001
            count, role = 0, "?"
        if count == 0:
            skipped.append(f"{text}（没找到）")
            continue
        el = _pick_main(loc) if count > 1 else loc.first
        if el is None:
            skipped.append(f"{text}（{count} 个都不可见）")
            continue
        note = f"（{role}，同名 {count} 取最大）" if count > 1 \
            else f"（{role}）"
        ok = False
        for attempt in (4000, 8000):               # 首次可能撞渲染/遮罩，重试一次
            try:
                el.click(timeout=attempt)
                ok = True
                break
            except Exception:                      # noqa: BLE001
                continue
        if ok:
            clicked.append(text + note)
            settle(page)
        else:
            skipped.append(f"{text}（没点开）")
    return {"clicked": clicked, "skipped": skipped}


def fill_triggers(page, dropdown_sel: str = "",
                  textbox_value: str = "A12345") -> int:
    """给可见表单控件填中性合法值，让「查询」类按钮真的发请求。

    真机取证（2026-11-01）：空条件/非法值点击查询零请求——前端校验拦截
    （「请选择车牌颜色」「请输入5-10000内的正整数」）。触发器必须按控件
    类型给合法值（全部语言模式）：
    - textbox → 字母数字中性值；
    - spinbutton（type=number）→ 100（中间值，避开 min/max 边界）；
    - 自定义下拉（组件库容器，dropdown_sel 传入通用容器选择器）→
      点开选**第一个可见 option**（枚举取值以页面为准，不臆造）。

    返回填了的控件数。已填的控件不覆盖（值留给人核对）。
    """
    filled = 0
    for bx in page.get_by_role("textbox").all():
        try:
            if bx.is_visible() and not bx.input_value():
                bx.fill(textbox_value)
                filled += 1
        except Exception:                      # noqa: BLE001
            continue
    for bx in page.get_by_role("spinbutton").all():
        try:
            if bx.is_visible() and not bx.input_value():
                bx.fill("100")
                filled += 1
        except Exception:                      # noqa: BLE001
            continue
    if dropdown_sel:
        for el in page.locator(dropdown_sel).all():
            try:
                if not el.is_visible():
                    continue
                el.click(timeout=3000)
                # popup 有淡入动画，立刻找会全不可见（真机取证）；
                # :visible 必须带——日历弹层的隐藏 li 也叫 li，DOM 序
                # 第一个常是它，点它超时 → 下拉没选上。
                page.wait_for_timeout(400)
                opt = page.locator("[role=option]:visible").first
                opt.click(timeout=3000)
                filled += 1
            except Exception:                  # noqa: BLE001
                continue
    return filled


def form_errors(page) -> list[str]:
    """收集表单校验红字（组件库通用错误消息类）。

    真机取证：触发器值过不了业务格式校验时查询零请求，页面只给红字
    （「车牌号格式错误」类）。采集器必须如实报拦截原因，不装成功——
    这是 V3.2「报页面自己写的校验文案，不报没头没尾的失败」纪律。
    """
    out: list[str] = []
    # 类名只匹配 error/message 通用子串（组件库约定），具体类名各家不同——
    # 真机取证：本项目错误类是业务组件类 plate-field-error + 全局
    # u-message--warning，标准 form-error 类反而抓不到。
    sel = "[class*=error],[class*=message]"
    for el in page.locator(sel).all():
        try:
            t = str(el.inner_text() or "").strip()
            if t and t not in out:
                out.append(t)
        except Exception:                      # noqa: BLE001
            continue
    return out
