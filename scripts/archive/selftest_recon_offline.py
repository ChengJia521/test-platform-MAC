#!/usr/bin/env python3
"""环境侦察 + 查表生成 的离线端到端自测（不连真实环境、不消耗登录次数）。

为什么要离线版：真实站点（172.16.41.212:8086 → Casdoor）**第 4 次登录起限流 12
分钟**，每验证一次都得赌账号。这里用一个本地假页面复刻真实 DOM 结构：

- 侧边栏是 `li[role=menuitem]`（「文本对、role 猜错」的元凶）；
- 页内有两个 tab「实时位置」（默认）/「历史轨迹」，**只在历史轨迹下才有**
  「停车时长阈值（分钟）」「查询时段」——这正是「只抓默认页 → 字段全未命中」的现场。

把「侦察 → 逐 tab 建表（带 context）→ 查表 → 生成脚本」整条链路真跑一遍（真启动 Chromium）。

跑法：.venv/Scripts/python.exe scripts/selftest_recon_offline.py
"""

from __future__ import annotations

import ast
import http.server
import os
import socketserver
import sys
import tempfile
import threading

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core.ui import recon, selector_map, selectors  # noqa: E402
from core.ui.script_generator import generate  # noqa: E402

PAGE = """<!doctype html><html lang="zh"><head><meta charset="utf-8">
<title>车辆查询</title>
<style>[role=tab]{padding:6px 12px;border:1px solid #ccc;display:inline-block}
[role=tab][aria-selected=true]{background:#06c;color:#fff}</style></head><body>
<aside>
  <ul role="menu">
    <li role="menuitem"><span>车辆查询</span></li>
    <li role="menuitem"><span>批量查询</span></li>
  </ul>
</aside>
<main>
  <div role="tablist" class="u-tabs">
    <div role="tab" class="u-tabs__item" aria-selected="true" data-panel="live">实时位置</div>
    <div role="tab" class="u-tabs__item" aria-selected="false" data-panel="hist">历史轨迹</div>
  </div>
  <div id="panel-live">
    <label>车牌颜色</label>
    <div class="u-select plate-field__color">
      <!-- uView 真实结构：内层 input 是 hidden，点击热区是 .u-select__wrapper -->
      <input type="text" placeholder="请选择车牌颜色"
             style="visibility:hidden;position:absolute;width:1px;height:1px">
      <div class="u-select__wrapper"><div class="u-select__text">请选择车牌颜色</div></div>
    </div>
    <div class="u-select__popper" style="display:none">
      <div class="u-select-dropdown"><ul class="u-select-dropdown__list" role="listbox">
        <li class="u-select-dropdown__item" role="option"><span>蓝色</span></li>
        <li class="u-select-dropdown__item" role="option"><span>黄绿色</span></li>
      </ul></div>
    </div>
    <label>车牌号</label><input name="plate" placeholder="请输入车牌号">
    <button type="button">查询</button>
    <button type="button">重置</button>
    <button type="button" id="batchBtn">批量导入</button>
    <button type="button" id="inlineBtn">批量查询</button>
    <button type="button" class="search-btn" data-tip="搜索"><i class="u-icon u-icon-search"></i></button>
    <!-- 真机 🔍 是裸 <i>（不在 button 里）且 cursor=auto 不是 pointer，
         2026-10-27 实测旧采集只认 pointer 把它漏了 → 用例「点击🔍」全线落 TODO -->
    <i class="u-icon plate-field__search" id="bareSearch" style="width:20px;height:20px;display:inline-block"></i>
  </div>
  <!-- 内联展开面板：不属于任何框架弹层类，靠可见元素 diff 才抓得到 -->
  <div id="inlinePane" style="display:none">
    <label>查询范围</label><input placeholder="请输入查询范围">
    <button type="button">执行批量查询</button>
  </div>
  <!-- 弹层面板：默认 display:none，触发式采集要点开才抓得到 -->
  <div class="u-popup" style="display:none">
    <div class="u-popup__close" style="cursor:pointer">✕</div>
    <label>模板选择</label><input placeholder="请选择模板">
    <button type="button">上传模板</button>
    <!-- 文件选择入口：input[type=file] 藏着，可见触发区是 role=button 的外层 -->
    <div class="u-upload" role="button">
      <img alt="上传" width="16" height="16">
      <span>点击或拖拽文件到此区域</span>
      <input type="file" class="u-upload__input" accept=".xlsx,.xls">
    </div>
  </div>
  <!-- 仅有 uView 动态 id、没有任何名字的控件：只能落 TODO，绝不能生成 [id=…] -->
  <input type="text" id="u-id-7777-9" style="width:80px;height:20px">
  <div id="panel-hist" style="display:none">
    <label>车牌号</label><input name="plate2" placeholder="请输入车牌号">
    <label for="hold">停车时长阈值（分钟）</label>
    <input id="hold" placeholder="请输入5-10000内的正整数">
    <label for="period">查询时段</label><input id="period" placeholder="请选择时段">
    <button type="button">查询</button>
  </div>
  <a href="/export.html">导出</a>
</main>
<script>
document.querySelectorAll('[role=tab]').forEach(function (el) {
  el.addEventListener('click', function () {
    document.querySelectorAll('[role=tab]').forEach(function (t) {
      t.setAttribute('aria-selected', String(t === el));
    });
    document.getElementById('panel-live').style.display =
      el.dataset.panel === 'live' ? '' : 'none';
    document.getElementById('panel-hist').style.display =
      el.dataset.panel === 'hist' ? '' : 'none';
  });
});
var colorPop = document.querySelector('.u-select__popper');
document.querySelector('.u-select__wrapper').addEventListener('click', function () {
  colorPop.style.display = colorPop.style.display === 'none' ? '' : 'none';
});
colorPop.querySelectorAll('.u-select-dropdown__item').forEach(function (el) {
  el.addEventListener('click', function () {
    document.querySelector('.plate-field__color .u-select__text').textContent =
      el.textContent;
    colorPop.style.display = 'none';
  });
});
var pop = document.querySelector('.u-popup');
document.getElementById('batchBtn').addEventListener('click', function () {
  pop.style.display = pop.style.display === 'none' ? '' : 'none';
});
pop.querySelector('.u-popup__close').addEventListener('click', function () {
  pop.style.display = 'none';
});
var pane = document.getElementById('inlinePane');
document.getElementById('inlineBtn').addEventListener('click', function () {
  pane.style.display = pane.style.display === 'none' ? '' : 'none';
});
</script>
</body></html>
"""

EXPORT = "<!doctype html><html lang='zh'><body><button>下载</button></body></html>"

STEPS = ("1、点击菜单【车辆查询】；2、在「车牌号」输入框输入「云F07017D」；"
         "3、选择「车牌颜色」为「蓝色」；4、点击【查询】；"
         "5、点击【批量导入】；6、点击【搜索】")
PANEL_STEPS = ("1、点击菜单【车辆查询】；2、点击【批量导入】；"
               "3、在「模板选择」输入框输入「模板A」；4、点击【上传模板】")
HIST_STEPS = ("1、点击菜单【车辆查询】；2、进入「车辆查询」「历史轨迹」table；"
              "3、将「停车时长阈值（分钟）」修改为10000；4、点击【查询】")
NO_NAV_STEPS = "1、将「停车时长阈值（分钟）」修改为10000；2、点击【查询】"

_fail = []


def ok(cond, msg):
    print(("  [OK]   " if cond else "  [FAIL] ") + msg)
    if not cond:
        _fail.append(msg)


def _serve(directory: str):
    """起一个只读静态服务（随机端口），返回 (base_url, shutdown)。"""
    handler = lambda *a, **kw: http.server.SimpleHTTPRequestHandler(  # noqa: E731
        *a, directory=directory, **kw)
    httpd = socketserver.TCPServer(("127.0.0.1", 0), handler)
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{port}/", httpd.shutdown


def _case(steps, title="【正向】车牌号查询"):
    return {"用例标题": title, "测试步骤": steps,
            "预期结果": "查询成功", "页面菜单": "车辆查询"}


def main() -> int:
    tmp = tempfile.mkdtemp(prefix="recon_selftest_")
    site = os.path.join(tmp, "site")
    os.makedirs(site)
    for name, body in (("index.html", PAGE), ("export.html", EXPORT)):
        with open(os.path.join(site, name), "w", encoding="utf-8") as f:
            f.write(body)
    # 别污染真实 data/kb：存表层（selector_map）持有 MAP_ROOT。
    selector_map.MAP_ROOT = os.path.join(tmp, "kb", "selectors")
    project = "自测项目"
    base, shutdown = _serve(site)
    try:
        print("1) 侦察（真启动 Chromium，本地假页面）")
        res = recon.recon(project, base)
        ok(res.get("ok"), f"recon ok（{res.get('error') or '无错误'}）")
        page = (res.get("pages") or [{}])[0]
        table = page.get("table") or {}
        ok(bool(table), f"映射表非空：{len(table)} 条")
        ok((table.get("车辆查询") or {}).get("role") == "menuitem",
           "「车辆查询」= role menuitem（与真实 DOM 一致）")
        ok((table.get("车辆查询") or {}).get("count") == 1,
           "「车辆查询」count=1（唯一命中）")
        ok((table.get("车牌号") or {}).get("placeholder") == "请输入车牌号",
           "「车牌号」记到 placeholder=请输入车牌号")
        c = table.get("车牌颜色") or {}
        ok(c.get("role") == "select-container" and c.get("cls") == "plate-field__color",
           f"「车牌颜色」= select-container（cls={c.get('cls')}，panel={c.get('panel')}）")
        ic = table.get("搜索") or {}
        ok(ic.get("kind") == "icon-btn" and ic.get("name_src") == "title"
           and ic.get("cls") == "search-btn",
           f"「搜索」= icon-btn（name_src={ic.get('name_src')}，cls={ic.get('cls')}）")
        ok((table.get("查询") or {}).get("role") == "button", "「查询」= button")
        ok((table.get("导出") or {}).get("role") == "link", "「导出」= link")
        ok(os.path.isfile(page.get("file") or ""), "映射表已落盘")
        ok(os.path.isfile(page.get("shot") or ""), "全页截图已落盘")
        ok(os.path.isfile(page.get("html") or ""), "page.content() 已落盘")
        # 裸图标 + cursor=auto：真机 🔍 形态（<i class="plate-field__search">，
        # 不在 button 里、cursor 不是 pointer）。旧采集只认 pointer，把它漏了，
        # 13 条用例的「点击🔍」全线落 TODO（2026-10-27 实测）。raw 层断言——
        # 表层同名去重会被 button.search-btn（title 来源）先占位。
        from core.ui import recon_collect as _rc
        from playwright.sync_api import sync_playwright
        with sync_playwright() as _pw:
            _b = _pw.chromium.launch()
            _pg = _b.new_page()
            _pg.goto(base)
            _raw = _pg.evaluate(_rc.COLLECT_JS)
            _b.close()
        bare = [r for r in _raw if r.get("cls") == "plate-field__search"
                and r.get("kind") == "icon-btn"]
        ok(bool(bare) and bare[0].get("name") == "搜索",
           "裸搜索图标（cursor=auto）也收录并命名「搜索」")

        print("2) 上下文遍历：页内两个 tab 各抓一遍")
        groups = page.get("groups") or []
        labels = [str(g.get("label") or "") for g in groups]
        ok("实时位置" in labels and "历史轨迹" in labels, f"上下文分组：{labels}")
        ok(not [s for s in (page.get("skipped") or [])
                if "没有弹出面板" not in str(s.get("reason"))],
           f"没有未完成入口（普通按钮无面板不算失败）：{page.get('skipped')}")
        tpl = table.get("模板选择") or next(
            (v for k, v in table.items() if k.startswith("模板选择@")), {})
        up = table.get("上传模板") or next(
            (v for k, v in table.items() if k.startswith("上传模板@")), {})
        ok(tpl.get("context") == "批量导入面板"
           and up.get("context") == "批量导入面板",
           "触发式采集：批量导入面板里的控件已进表（context=批量导入面板）")
        rng = table.get("查询范围") or next(
            (v for k, v in table.items() if k.startswith("查询范围@")), {})
        ok(rng.get("context") == "批量查询面板",
           "内联展开面板（无框架弹层类）也进表：context=批量查询面板")
        ok((table.get("停车时长阈值（分钟）") or {}).get("context") == "历史轨迹",
           "「停车时长阈值（分钟）」context=历史轨迹（只在历史轨迹 tab）")
        ok(not (table.get("车牌号") or {}).get("context"),
           "默认上下文的「车牌号」不带 context")
        ok("车牌号@历史轨迹" in table, "同名不同 tab 并存：车牌号@历史轨迹")
        hist = [g for g in groups if g.get("label") == "历史轨迹"]
        ok(bool(hist) and hist[0].get("count", 0) > 0,
           f"历史轨迹 {hist[0].get('count') if hist else 0} 个元素")
        ok(bool(hist) and os.path.isfile(hist[0].get("shot") or ""),
           "历史轨迹 截图落盘（文件名带 context）")
        ok(res.get("contexts", 0) >= 2, f"结果里带上下文数：{res.get('contexts')}")

        print("3) 缓存复用：表在有效期内，无需再侦察")
        st = selectors.summary(project)
        ok(st["ready"] and not st["expired"], f"summary: {st['entries']} 条 / 未过期")
        ok(st.get("contexts", 0) >= 2, f"summary 带上下文数：{st.get('contexts')}")
        ttl_file = selectors.map_file(project, "/")
        before = os.path.getmtime(ttl_file)
        generate([_case(STEPS)], base, project)
        ok(os.path.getmtime(ttl_file) == before, "生成脚本不会再触发侦察（表未被改写）")

        print("4) 查表生成：点击走真实 role，未命中项可见")
        report: dict = {}
        script, skipped = generate([_case(STEPS)], base, project, report=report)
        ast.parse(script)                      # 生成物必须是合法 Python
        ok(not skipped, "用例可自动化")
        ok('_click_named(page, "车辆查询")' in script,
           "第一步变成 _click_named(page, \"车辆查询\")")
        ok('_click_named(page, "查询")' in script, "【查询】也走 _click_named")
        ok("SELECTORS = {" in script, "映射表已注入脚本（SELECTORS）")
        ok("'车辆查询': {'role': 'menuitem'" in script, "注入的 role 是 menuitem")
        ok(f'_fill(page, "车牌号", "云F07017D")' in script, "字段仍走 _fill（运行时查表）")
        ok("请确认该字段的定位器" not in script, "命中的字段不再挂 TODO")
        ok('_click_named(page, "批量导入")' in script
           and "批量导入" not in (report.get("misses") or []),
           "「批量导入」已侦察到（不再是未命中）")
        ok('_click_named(page, "搜索")' in script, "图标按钮「搜索」也走 _click_named")
        ok("'kind': 'icon-btn'" in script, "注入的表含 icon-btn 条目")
        ok(report.get("hit", 0) >= 4, f"记账命中 {report.get('hit')} 条")
        ok(not (report.get("misses") or []),
           f"整条用例没有未命中项了：{report.get('misses')}")

        print("4.5) 弹层用例：面板里的控件按 context 命中，不再未实现")
        rep_p: dict = {}
        script_p, skipped_p = generate([_case(PANEL_STEPS, "【正向】批量导入面板")],
                                       base, project, report=rep_p)
        ast.parse(script_p)
        ok(not skipped_p and not (rep_p.get("unimplemented") or []),
           f"弹层用例可自动化：{rep_p.get('unimplemented')}")
        ok('_click_named(page, "批量导入")' in script_p, "先点开面板")
        ok('_fill(page, "模板选择", "模板A")' in script_p,
           "弹层里的「模板选择」命中 @批量导入面板 条目")
        ok('_click_named(page, "上传模板")' in script_p, "弹层里的「上传模板」可点")
        desc = selectors.describe(report)
        ok("命中率" in desc and "100%" in desc, f"人话摘要：{desc}")

        print("5) 上下文联动：切了 tab 的用例，字段命中历史轨迹的条目")
        rep2: dict = {}
        script2, _ = generate([_case(HIST_STEPS, "【边界】停车时长阈值取最大值")],
                              base, project, report=rep2)
        ast.parse(script2)
        ok('_click_named(page, "历史轨迹")' in script2, "生成了切换 tab 的点击")
        line = [ln for ln in script2.splitlines() if "停车时长阈值" in ln]
        ok(bool(line) and "TODO" not in line[0],
           f"历史轨迹字段命中映射表、不留 TODO：{line[0].strip() if line else '（缺）'}")
        ok(rep2.get("ctx_miss", 0) == 0, "切了 tab 就不该有「上下文不匹配」记账")

        print("6) 缺切换动作 → 明确指出字段属于历史轨迹（而不是普通未命中）")
        rep3: dict = {}
        script3, _ = generate([_case(NO_NAV_STEPS, "【异常】未切 tab")],
                             base, project, report=rep3)
        ast.parse(script3)
        ok("属于【历史轨迹】" in script3, "脚本注释里写明该字段属于【历史轨迹】")
        ok("切换到历史轨迹" in script3, "并指出缺「切换到历史轨迹」动作")
        ok(rep3.get("ctx_miss", 0) >= 1,
           f"记账：{rep3.get('ctx_miss')} 项 context 不匹配")
        ok("其它 tab" in selectors.describe(rep3),
           f"摘要带上上下文提示：{selectors.describe(rep3)}")

        print("7) 无表项目：走 _click_named 语义链（不再裸猜 button）")
        plain, _ = generate([{"用例标题": "【正向】无表", "测试步骤": "1、点击【查询】",
                              "预期结果": "成功"}], base, "")
        ast.parse(plain)
        ok('_click_named(page, "查询")' in plain and "get_by_role('button'" not in plain,
           "无表时也走 _click_named 语义链（不再裸猜 button）")
        ok("SELECTORS = {" not in plain, "无表时不注入空 SELECTORS")

        print("8) uView 自定义下拉：_select_value 点容器 → 等弹层 → 点选项（真浏览器）")
        from playwright.sync_api import sync_playwright
        from core.ui.locator_blocks import LOCATOR_HELPERS
        ns = {}
        exec(compile(LOCATOR_HELPERS, "<helpers>", "exec"), ns)
        ns["SELECTORS"] = selectors.entries_of(selectors.load_page(project, "/"))
        with sync_playwright() as pw:
            br = pw.chromium.launch(headless=True)
            pg = br.new_context().new_page()
            pg.goto(base)
            ns["_select_value"](pg, "车牌颜色", "蓝色")
            ok("蓝色" in pg.locator(".plate-field__color").inner_text(),
               "点开容器选中「蓝色」")
            try:
                ns["_select_value"](pg, "车牌颜色", "不存在色")
                ok(False, "选不存在的选项应当报错")
            except AssertionError as e:
                msg = str(e)
                ok("plate-field__color" in msg and "弹出层" in msg,
                   f"失败报错带容器与面板状态：{msg[:80]}")
            br.close()
        print("9) 本轮批量修复：动态 id / file-entry / 填动词 / 浏览器刷新 / _fill_any")
        ok(not [k for k in table if str(k).startswith("u-id-")],
           "映射表没有 u-id-* 键（动态 id 不当定位依据）")
        ok(not [v for v in table.values() if str(v.get("id") or "").startswith("u-id-")],
           "条目的 id 字段也不记 u-id-*")
        fe = table.get("上传") or {}
        ok(fe.get("kind") == "file-entry" and fe.get("file") == "1",
           f"弹层里的文件入口进表：kind={fe.get('kind')}（context={fe.get('context')}）")
        rep9: dict = {}
        s9, sk9 = generate([_case("1、输入车牌号陕YH0009，车牌颜色填黄绿色；"
                                  "2、点击浏览器刷新按钮重新加载页面；"
                                  "3、输入陕YH0009并点击【上传】",
                                  "【正向】批量修复回归")], base, project, report=rep9)
        ast.parse(s9)
        ok('_fill(page, "车牌颜色", "黄绿色")' in s9,
           "「车牌颜色填黄绿色」的填-动词也翻成 _fill")
        ok("page.reload()" in s9 and 'name="浏览器"' not in s9,
           "「点击浏览器刷新按钮」只产 page.reload()，不再点 name=浏览器")
        ok("_fill_any(page" in s9, "没写字段名的输入走 _fill_any（等首个可见 input）")
        from playwright.sync_api import sync_playwright as _spw
        with _spw() as pw:
            br = pw.chromium.launch(headless=True)
            pg = br.new_context().new_page()
            pg.goto(base)
            try:
                ns["_fill_any"](pg, "云F07017D")
                got = pg.locator('input[name="plate"]').input_value()
                ok(got == "云F07017D",
                   f"_fill_any 跳过隐藏的 u-select 组合框，填进可见的车牌号输入框（got={got}）")
            except AssertionError as e:
                ok(False, f"_fill_any 失败：{e}")
            br.close()
    finally:
        shutdown()
    print()
    if _fail:
        print(f"失败 {len(_fail)} 项：" + "；".join(_fail))
        return 1
    print("全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
