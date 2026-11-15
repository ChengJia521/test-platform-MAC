"""BSK 真机菜单树采集：展开顶部菜单 → 快照 diff 出子项 → 落盘菜单树 JSON。

为什么独立成脚本（2026-11-11）：菜单名在提测前频繁变更，ego 采的树已过期
（顶部菜单对不上真机）；BSK 快照直接给出带角色编号的真机菜单，本脚本把它
固化成与旧 ego_menu_tree.json 同形状的 `bsk_menu_tree.json`，消费方按需切换。

用法：
  python scripts/bsk_menu_tree.py <项目名> [--url <被测地址>]

被测地址缺省取 env_profile.json 的 base_url。登录未完成时走 request-help
交还给人（与 recon_bsk 后端同一套等待逻辑）。纯 CLI 驱动，零 LLM token。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.ui import recon_bsk as rb          # noqa: E402  复用 CLI 封装与登录等待
from core.ui import state_facts             # noqa: E402  safe_project 落盘规则

_MENU_RE = re.compile(r'^(\s*)@e(\d+) menuitem "([^"]+)"')
_GROUP_RE = re.compile(r'^(\s*)group "([^"]+)"')
_BTN_RE = re.compile(r'^(\s*)@e\d+ button "([^"]+)"')
_TAB_RE = re.compile(r'^\s*(?:@e\d+\s+)?tab "([^"]+)"')

# 直达页里这些是**操作按钮**不是功能分区，混进菜单树会把「查询/刷新」当页面名。
# 只收通用交互词，不含任何业务名词。
MAX_ITEMS = 64        # 页内功能项上限：挡噪声，不截同页真实功能

_NOISE = ("查询", "搜索", "重置", "刷新", "导出", "导入", "下载", "上传", "保存",
          "提交", "删除", "新增", "编辑", "修改", "取消", "确定", "关闭", "返回",
          "收起菜单", "全屏", "批量", "打印", "复制", "查看", "选择")

# 账号/头像入口的通用 UI 语义（不含任何业务名词）：这些入口的下拉里挂着
# 「顶部菜单之外的页面」，只采顶部菜单会漏掉。
_ACCOUNT_HINT = re.compile(r"用户|账户|账号|头像|个人|我的|登录人")


def _menuitems(snapshot_text: str) -> list[tuple[int, str, str]]:
    """快照文本 → [(缩进, ref, 名称)]，只留 menuitem 行。"""
    out = []
    for line in str(snapshot_text or "").splitlines():
        m = _MENU_RE.match(line.rstrip())
        if m:
            out.append((len(m.group(1)), "@e" + m.group(2), m.group(3).strip()))
    return out


def _base_url(project: str, url_arg: str) -> str:
    if url_arg:
        return url_arg
    p = os.path.join("data", "projects", project, "config", "env_profile.json")
    try:
        with open(p, encoding="utf-8") as fh:
            return str((json.load(fh) or {}).get("base_url") or "")
    except Exception:                              # noqa: BLE001
        return ""


def _page_groups(snapshot_text: str) -> list[str]:
    """快照 → 页内**功能分区里的按钮名**（直达页的功能层）。

    真机实测（2026-11-11）：直达页没有 side menu，也没有 role=tab——功能是
    `group "分区标题"` 这类分区里的按钮（功能按钮 A / B / C）。
    所以按无障碍树的结构取：group 行之后、缩进更深的 button 才是功能项；
    纯操作按钮（查询/刷新/导出…）按通用交互词剔掉。
    """
    items: list[str] = []
    group_indent = -1
    for line in str(snapshot_text or "").splitlines():
        t = _TAB_RE.match(line.rstrip())          # 页签本身就是功能层
        if t:
            name = t.group(1).strip()
            if name and len(name) <= 16 and name not in _NOISE and name not in items:
                items.append(name)
            continue
        g = _GROUP_RE.match(line.rstrip())
        if g:
            group_indent = len(g.group(1))
            continue
        if group_indent < 0:
            continue
        b = _BTN_RE.match(line.rstrip())
        if not b:
            continue
        if len(b.group(1)) <= group_indent:      # 缩进回退 = 离开该分区
            group_indent = -1
            continue
        name = b.group(2).strip()
        if not name or len(name) > 16 or any(w == name for w in _NOISE):
            continue
        # 无障碍树里的未渲染占位与输入框提示不是功能名（真机实测：`v-if v-if`、
        # `请选择追踪号`），留着会把「请选择…」写成页面名。
        if "v-if" in name or name.startswith(("请选择", "请输入", "请填写")):
            continue
        if name not in items:
            items.append(name)
    # 上限只挡噪声（图形页按钮常成百上千）。真机实测：一屏管全车的追踪功能与
    # 追踪方式会一起落进这里，16 会把同页功能截掉一半。
    if len(items) > MAX_ITEMS:
        print("  警告：页内功能项 %d 个超过上限 %d，只保留前 %d 个，请人工核对快照"
              % (len(items), MAX_ITEMS, MAX_ITEMS))
    return items[:MAX_ITEMS]


def _page_tabs(sid: str, ref: str, ctx: str) -> list[str]:
    """点开直达页，读它**页内功能分区**的名字（零 token，只解析无障碍快照）。

    慢一点没关系：只对「顶部菜单没有子项」的那几个页做，且失败就返回空——
    菜单树多一列是增益，采不到不影响侧栏部分。
    """
    try:
        rb._run(["click", "--ref", ref, "--session", sid, "--context", ctx])
        time.sleep(3.0)
        rb._sync(sid)
        return _page_groups(rb._run(["snapshot", "--session", sid]).stdout)
    except Exception:                          # noqa: BLE001  采不到就空着
        return []


def _account_menu(sid: str, ctx: str, seen: set[str],
                  account: str) -> tuple[str, list[str]]:
    """点开右上角账号/头像入口，采顶部菜单之外的下拉项（零 token，纯快照解析）。

    真机实测（2026-11-11）：个人中心一类页面不在顶部菜单里，挂在前端的账号
    下拉；只采顶部菜单会让一批功能单元查不到页面出处。判据只用通用 UI 语义
    （账号/头像/我的…）与登录账号名本身，不认任何业务名词。
    """
    snap = rb._run(["snapshot", "--session", sid]).stdout
    picked, label = "", ""
    for line in str(snap or "").splitlines():
        m = _BTN_RE.match(line.rstrip())
        if not m:
            continue
        name = m.group(2).strip()
        if (account and account.lower() in name.lower()) or _ACCOUNT_HINT.search(name):
            ref = re.search(r"@e\d+", line)
            if ref:
                picked, label = ref.group(0), name
                break
    if not picked:
        return "", []
    try:
        rb._run(["click", "--ref", picked, "--session", sid, "--context", ctx])
        time.sleep(2.0)
        rb._sync(sid)
        items = [nm for _i, _r, nm in
                 _menuitems(rb._run(["snapshot", "--session", sid]).stdout)
                 if nm not in seen]
        return label, items
    except Exception:                          # noqa: BLE001  采不到就空着
        return "", []


def _account_of(project: str) -> str:
    """登录账号名（用于在快照里认出「哪个按钮是账号入口」）；取不到返回空。"""
    try:
        return str(rb._creds(project)[0] or "")
    except Exception:                          # noqa: BLE001
        return ""


def main() -> int:
    ap = argparse.ArgumentParser(description="BSK 真机菜单树采集")
    ap.add_argument("project")
    ap.add_argument("--url", default="")
    args = ap.parse_args()
    base = _base_url(args.project, args.url).rstrip("/")
    if not base:
        print("缺被测地址：env_profile 无 base_url，请用 --url 显式传入")
        return 2
    started = rb._run(["session", "start", "--no-focus", "--json"])
    sid = str(rb._json_of(started).get("session_id") or "")
    if not sid:
        print("会话启动失败：%s" % rb._json_of(started).get("error"))
        return 1
    try:
        rb._run(["navigate", base + "/", "--session", sid,
                 "--wait-until", "load", "--timeout", "60s"])
        ctx = obs = ""
        for _ in range(6):                       # SPA 首屏慢：sync 到页面就绪
            time.sleep(1.5)
            synced = rb._sync(sid)
            ctx, obs = rb._ids(synced)
            if ctx:
                break
        if not ctx:
            print("同步失败：%s" % synced.get("error"))
            return 1
        n_pwd = rb._evaluate(sid, rb._PWD_PROBE, ctx, obs)
        if isinstance(n_pwd, int) and n_pwd > 0:
            print("站点未登录：已发起人工接管，请在 Agent 窗口完成登录…")
            if not rb._wait_login(sid, ctx, obs, base):
                print("登录等待超时")
                return 1
            synced = rb._sync(sid)
            ctx, obs = rb._ids(synced)
        snap = rb._run(["snapshot", "--session", sid]).stdout
        tops = _menuitems(snap)
        if not tops:
            print("快照里没有 menuitem（页面可能未渲染完）")
            return 1
        top_names = {name for _i, _r, name in tops}
        tree: list[dict] = []
        seen: set[str] = set(top_names)
        last_tabs: list[str] = []
        for _indent, ref, name in tops:
            # 组间回到基线再展开：上一组若是「直达页」会被点进去，侧栏停留在
            # 展开状态，它的子项就会被下一组当成自己的（真机实测：系统管理的
            # 13 项串到了运营管理名下）。导航后 ref 全部失效，必须重新定位。
            if tree:
                rb._nav(sid, base + "/")
                time.sleep(1.5)
                fresh = {nm: r for _i, r, nm in _menuitems(
                    rb._run(["snapshot", "--session", sid]).stdout)}
                if name not in fresh:
                    print("  %s（基线重置后找不到该菜单，跳过）" % name)
                    continue
                ref = fresh[name]
            synced = rb._sync(sid)
            ctx, obs = rb._ids(synced)
            items: list[str] = []
            for how in ("hover", "click"):
                rb._run([how, "--ref", ref, "--session", sid, "--context", ctx])
                time.sleep(1.8)
                synced = rb._sync(sid)
                ctx, obs = rb._ids(synced)
                sub = _menuitems(rb._run(["snapshot", "--session", sid]).stdout)
                items = [nm for _i, _r, nm in sub if nm not in seen]
                if items:
                    break
            tabs: list[str] = []
            if not items:                        # 直达页：采页内功能分区
                tabs = _page_tabs(sid, ref, ctx)
                if tabs and tabs == last_tabs:
                    # 和上一页一样 = 点击没换页（真机实测：图形页点击无效），
                    # 记成空，别把上一页的功能挂到这一页名下。
                    tabs = []
                last_tabs = tabs or last_tabs
            for nm in items:
                seen.add(nm)
            tree.append({"top": name, "items": items, "tabs": tabs})
            print("  %s (子项 %d / 页内功能 %d)" % (name, len(items), len(tabs)))
        acct_top, acct_items = _account_menu(sid, ctx, seen, _account_of(args.project))
        if acct_items:
            seen.update(acct_items)
            tree.append({"top": acct_top or "账号菜单", "items": acct_items, "tabs": []})
            print("  %s (账号下拉 %d)" % (acct_top or "账号菜单", len(acct_items)))
        out = os.path.join("data", "kb", "selectors",
                           state_facts.safe_project(args.project),
                           "bsk_menu_tree.json")
        os.makedirs(os.path.dirname(out), exist_ok=True)
        with open(out, "w", encoding="utf-8") as fh:
            json.dump({"source": "bsk", "captured_at": time.strftime(
                           "%Y-%m-%d %H:%M:%S"),
                       "note": "提测前菜单名易变；变更后重跑本脚本刷新",
                       "topMenus": tree}, fh, ensure_ascii=False, indent=1)
        print("已落盘 %s（顶部 %d 组）" % (out, len(tree)))
        return 0
    finally:
        try:
            rb._run(["session", "stop", sid], timeout=30)
        except Exception:                          # noqa: BLE001
            pass


if __name__ == "__main__":
    raise SystemExit(main())
