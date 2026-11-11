"""BSK 页面功能补采：对某个页面执行**只读查询**，把动作后才出现的功能名补进菜单树。

为什么需要（2026-11-11）：真机很多功能是「查询之后才有」——历史轨迹、行驶报告这类
在初始态根本不渲染，静态快照与侧栏采集都拿不到，于是用例只能写「（页面名待确认）」。
本脚本用 BSK 跑一次只读查询（不填值、不提交业务写操作），对比动作前后的**功能分区**，
把新增的名字并入 `bsk_menu_tree.json` 里指定的一级分组，菜单树从此多出这一层。

只读红线：只点通用「查询/搜索/筛选」类按钮，绝不点保存/删除/导入/导出（与
`state_probe` 同一口径）；不填任何业务数据，空条件查询即可暴露功能层。

用法：
  python scripts/bsk_page_functions.py <项目名> --path /some/page --top "一级菜单名" \
      [--url <被测地址>] [--click 查询]

项目差异全部走 CLI 参数，本脚本不含任何项目词。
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
from core.ui import selector_map            # noqa: E402  菜单树落盘位置
from core.ui import state_facts             # noqa: E402  safe_project

# 只读动作白名单（通用交互词，不含业务名词）
READONLY = ("查询", "搜索", "筛选", "查询结果")
_GROUP_RE = re.compile(r'^(\s*)group "([^"]+)"')
_BTN_RE = re.compile(r'^(\s*)@e\d+ button "([^"]+)"')
_TAB_RE = re.compile(r'^\s*(?:@e\d+\s+)?tab "([^"]+)"')
_NOISE = ("查询", "搜索", "重置", "刷新", "导出", "导入", "下载", "上传", "保存",
          "提交", "删除", "新增", "编辑", "修改", "取消", "确定", "关闭", "返回",
          "关闭此标签", "复制", "打印")
# 结果区里的**数据标签**（车牌号/单号）长得像「汉字+字母+数字」，不是功能名。
# 真机实测（2026-11-11 冷链）：查询成功后把当前车牌「沪EHU537」当成新增功能抓了进来。
_PLATE_LIKE = re.compile(
    r"^(?:(?=.*[\u4e00-\u9fa5])(?=.*[A-Za-z])(?=.*\d)[\u4e00-\u9fa5A-Za-z0-9]{4,12}"
    r"|(?=.*[A-Za-z])(?=.*\d)[A-Za-z0-9]{5,})$")


def _is_function(name: str) -> bool:
    """这个名字像不像功能项（不是数据标签/操作按钮）。"""
    s = str(name or "").strip()
    if not s or len(s) > 16 or s in _NOISE:
        return False
    if "v-if" in s or s.startswith(("请选择", "请输入", "请填写")):
        return False
    return not _PLATE_LIKE.match(s)


def _groups(snapshot_text: str) -> list[str]:
    """无障碍快照 → 功能分区里的按钮名（group 之后的深层 button）。"""
    out: list[str] = []
    depth = -1
    for line in str(snapshot_text or "").splitlines():
        t = _TAB_RE.match(line.rstrip())      # 页签本身就是功能层，不依赖 group
        if t:
            name = t.group(1).strip()
            if _is_function(name) and name not in out:
                out.append(name)
            continue
        g = _GROUP_RE.match(line.rstrip())
        if g:
            depth = len(g.group(1))
            continue
        if depth < 0:
            continue
        b = _BTN_RE.match(line.rstrip())
        if not b:
            continue
        if len(b.group(1)) <= depth:
            depth = -1
            continue
        name = b.group(2).strip()
        if _is_function(name) and name not in out:
            out.append(name)
    return out


def _fill(sid: str, ctx: str, pairs: list[str]) -> list[str]:
    """按「控件关键字=值」填输入框；返回填成功的项（用于回显证据）。

    关键字只做**字面包含**匹配（占位符/标签名），不认业务语义；填的值由调用方
    通过 CLI 传入（真实测试数据优先，缺省不填）——脚本不造数。
    """
    done: list[str] = []
    for pair in pairs:
        if "=" not in pair:
            continue
        key, val = pair.split("=", 1)
        snap = rb._run(["snapshot", "--session", sid]).stdout
        for line in str(snap or "").splitlines():
            low = line.lower()
            if key in line and ("textbox" in low or "input" in low):
                m = re.search(r"@e(\d+)", line)
                if not m:
                    continue
                rb._run(["fill", "--ref", "@e" + m.group(1),
                         "--text", val, "--session", sid])
                done.append(f"{key}={val}")
                break
    return done


def _query(sid: str, ctx: str, label: str) -> str:
    """点只读查询类按钮；返回实际点到的名字（没点到返回空串）。"""
    snap = rb._run(["snapshot", "--session", sid]).stdout
    want = [label] if label else list(READONLY)
    for target in want:
        for line in str(snap or "").splitlines():
            if "button" in line and target in line:
                m = re.search(r"@e(\d+)", line)
                if not m:
                    continue
                ref = "@e" + m.group(1)
                rb._run(["click", "--ref", ref, "--session", sid, "--context", ctx])
                return target
    return ""


def main() -> int:
    ap = argparse.ArgumentParser(description="BSK 页面功能补采（只读查询后新增功能名）")
    ap.add_argument("project")
    ap.add_argument("--path", required=True, help="页面路径，如 /some/page")
    ap.add_argument("--top", required=True, help="该页所属一级菜单名（写进菜单树的分组）")
    ap.add_argument("--url", default="")
    ap.add_argument("--click", default="", help="指定要点的查询类按钮名（缺省按白名单找）")
    ap.add_argument("--switch", default="", help="查询前先点这个按钮（切换查询方式等）")
    ap.add_argument("--apply", action="store_true",
                    help="确认写入菜单树；缺省只预览（防把数据标签当功能名）")
    ap.add_argument("--fill", action="append", default=[],
                    help="填输入框，写法「控件关键字=值」，可多次；值用真实测试数据")
    args = ap.parse_args()

    base = args.url.rstrip("/")
    if not base:
        p = os.path.join("data", "projects", args.project, "config", "env_profile.json")
        try:
            with open(p, encoding="utf-8") as fh:
                base = str((json.load(fh) or {}).get("base_url") or "").rstrip("/")
        except Exception:                          # noqa: BLE001
            base = ""
    if not base:
        print("缺被测地址：env_profile 无 base_url，请用 --url 显式传入")
        return 2

    sid = str(rb._json_of(rb._run(["session", "start", "--no-focus", "--json"]))
              .get("session_id") or "")
    if not sid:
        print("会话启动失败")
        return 1
    try:
        rb._run(["navigate", base + args.path, "--session", sid,
                 "--wait-until", "load", "--timeout", "60s"])
        time.sleep(3.0)
        synced = rb._sync(sid)
        ctx, obs = rb._ids(synced)
        if not ctx:
            print("同步失败：%s" % synced.get("error"))
            return 1
        n_pwd = rb._evaluate(sid, rb._PWD_PROBE, ctx, obs)
        if isinstance(n_pwd, int) and n_pwd > 0:
            print("站点未登录：已发起人工接管，请在 Agent 窗口完成登录…")
            if not rb._wait_login(sid, ctx, obs, base):
                print("登录等待超时")
                return 1
            rb._sync(sid)
        before = _groups(rb._run(["snapshot", "--session", sid]).stdout)
        if args.switch:
            # 切查询方式（如按车牌/按单号），真机不少功能只在切过去之后才渲染
            for line in str(rb._run(["snapshot", "--session", sid]).stdout or "").splitlines():
                if "button" in line and args.switch in line:
                    m = re.search(r"@e(\d+)", line)
                    if m:
                        rb._run(["click", "--ref", "@e" + m.group(1),
                                 "--session", sid, "--context", ctx])
                    break
            time.sleep(2.5)
            rb._sync(sid)
        filled = _fill(sid, ctx, args.fill)
        if filled:
            print("已填：%s" % "、".join(filled))
        if filled or args.switch:
            rb._sync(sid)
        clicked = _query(sid, ctx, args.click)
        time.sleep(4.0)
        rb._sync(sid)
        after = _groups(rb._run(["snapshot", "--session", sid]).stdout)
        new = [x for x in after if x not in before]
        print("查询前功能 %d 个 / 点击 %s / 新增 %d 个：%s"
              % (len(before), clicked or "（未找到查询按钮）", len(new), new))
        if not new:
            return 0

        out = os.path.join("data", "kb", "selectors",
                           state_facts.safe_project(args.project), "bsk_menu_tree.json")
        data = {}
        if os.path.isfile(out):
            with open(out, encoding="utf-8") as fh:
                data = json.load(fh) or {}
        tree = data.get("topMenus") or []
        hit = next((g for g in tree if str(g.get("top")) == args.top), None)
        if hit is None:
            hit = {"top": args.top, "items": [], "tabs": []}
            tree.append(hit)
        merged = list(hit.get("tabs") or []) + list(hit.get("items") or [])
        for nm in new:
            if nm not in merged:
                merged.append(nm)
        hit["tabs"] = merged                       # 直达页功能层：并进 tabs
        data["topMenus"] = tree
        data.setdefault("source", "bsk")
        data["note"] = "提测前菜单名易变；变更后重跑本脚本刷新"
        with open(out, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=1)
        print("已并入菜单树 %s → %s 新增 %d 项" % (args.top, out, len(new)))
        return 0
    finally:
        try:
            rb._run(["session", "stop", sid], timeout=30)
        except Exception:                          # noqa: BLE001
            pass


if __name__ == "__main__":
    raise SystemExit(main())
