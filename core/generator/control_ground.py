"""控件名出处校验：只揪**真编造的操作入口**，不误伤测试数据。

2026-11-12 实测口径澄清（重要）：语料里 3473 个引号词，若只查页面快照，
2271 个"查无出处"；但把 PRD 原文、测试数据格式一起算进来，真正可疑的只剩
560 个，且 Top 全是「川ABN0992」「张三」「13800138000」这类**合成测试数据**——
按项目铁律，数据值按格式合成不算编造。真正需要拦的是「确认导入」这种
**页面上不存在的操作入口名**：它让用例看起来测过了，实际根本没这个按钮。

所以这里的判据只有三条同时成立才算编造：
1. 引号内容含动作词（新增/导入/查询…）——是操作入口，不是数据值；
2. 需求原文里没有；
3. 本页真机快照里没有（含列头/枚举/行样本）。

命中不删用例、不改写语义，只在备注标出处缺口并登记待澄清——删了丢覆盖，
留着不标就是假装有据。
"""

from __future__ import annotations

import json
import os
import re

from core.ui import selector_map
from core.ui.assertion_tokens import split_expect

# 动作词是**语言模式**，不是业务词：任何 Web 系统的操作入口都长这样。
_ACT = ("新增", "添加", "新建", "创建", "导入", "导出", "查询", "搜索", "重置",
        "保存", "提交", "删除", "移除", "编辑", "修改", "查看", "详情", "确定",
        "取消", "返回", "关闭", "刷新", "下载", "上传", "登录", "退出", "展开",
        "收起", "启用", "停用", "确认", "发送", "复制", "打印")
# 【】是本平台的强标记：断言层拿它当定位目标，控件名几乎都写在这里。
# 只认「」会整批漏掉——「确认导入」就是这么一直被当成有据的。
_QUOTED = re.compile(r"[「『【]([^」』】]{2,20})[」』】]")
# 提示文案/问句不是控件名：实测误判样本「是否确认删除名称为X的数据项？」「附件最多
# 上传 5 个」「已收到反馈…请重新提交」都含动作词，但它们有句末标点或明显过长；
# 「草稿未提交」是状态文案，动作词出现在第 4 字之后——按钮名不会这样。
_SENT = ("。", "？", "?", "！", "!", "，", ",", "；", ";")
_MAX_ACTOR = 12           # 按钮/入口名不会超过这个长度
# 用例里的结构性标记，不是控件名（通用维度词，不是业务词）。
_TAGS = ("正向", "异常", "边界", "待确认", "口径", "反向", "兼容", "性能")
_FILE_EXT = (".xlsx", ".xls", ".csv", ".doc", ".docx", ".pdf", ".txt",
             ".png", ".jpg", ".zip")     # 文件名不是控件（「用户导入模板.xlsx」）
_AT_HEAD = 2              # 动作词必须出现在前 3 个字
# 分隔符含「中文之间的连字符」：用例页面菜单实测有 A-B、A → B、A/B 三种写法；
# 英文路径里的连字符（interface-log）不能切，所以只认中文之间的 -。
_SEC = re.compile(r"[>＞→/｜|—–]+|(?<=[\u4e00-\u9fa5])\s*[-－]\s*(?=[\u4e00-\u9fa5])")
_PATH_IN = re.compile(r"(/[A-Za-z0-9_\-/]{3,})")

__all__ = ["scan", "vocab_of", "is_action"]


def is_action(text: str) -> bool:
    """引号内容是不是「操作入口名」——只有它才按控件做出处校验。

    四条形态约束把提示文案挡在外面（都是实测误判样本逼出来的）：
    句末标点、超长、占位标记、动作词不在开头。
    """
    s = str(text or "").strip()
    if not s or len(s) > _MAX_ACTOR or any(c in s for c in _SENT):
        return False
    if s in _TAGS or s.startswith(("【", "[", "待确认")):  # 标记/占位，不是控件
        return False
    if s.lower().endswith(_FILE_EXT):          # 上传文件名不是操作入口
        return False
    return any(0 <= s.find(a) <= _AT_HEAD for a in _ACT)


def _locate(text: str, routes: dict[str, str]) -> str:
    s = str(text or "").strip()
    m = _PATH_IN.search(s)
    if m:
        return m.group(1).rstrip("/")
    parts = [x.strip() for x in _SEC.split(re.sub(r"[（(][^）)]*[）)]", "", s))
             if x.strip()]
    for leaf in reversed(parts):
        if leaf in routes:
            return routes[leaf]
    for leaf in reversed(parts):
        if len(leaf) < 3:
            continue
        hits = [p for n, p in routes.items()
                if n.startswith(leaf) or leaf.startswith(n)]
        if len(hits) == 1:
            return hits[0]
    return ""


def _routes(project: str) -> dict[str, str]:
    try:
        base = os.path.dirname(selector_map.map_file(project, "menu"))
        with open(os.path.join(base, "bsk_routes.json"), encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return {}
    out: dict[str, str] = {}
    for r in data.get("routes") or []:
        name, path = str(r.get("menu") or "").strip(), str(r.get("path") or "")
        if name and path and name not in out:
            out[name] = path
    return out


def vocab_of(project: str, path: str) -> set[str]:
    """一页的真机词表：控件名/标签/占位/标题/枚举值 + 行样本里的词。"""
    words: set[str] = set()
    for e in (selector_map.load_page(project, path) or {}).values():
        if not isinstance(e, dict):
            continue
        for k in ("name", "label", "placeholder", "title"):
            v = str(e.get(k) or "").strip()
            if v:
                words.add(v)
        for v in (e.get("options") or []):
            if str(v).strip():
                words.add(str(v).strip())
    try:
        base = os.path.dirname(selector_map.map_file(project, "menu"))
        with open(os.path.join(base, "paging.json"), encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return words
    for p in data.get("pages") or []:
        if str(p.get("path") or "") != path:
            continue
        txt = " ".join([str(p.get("text") or "")]
                       + [str(x) for x in (p.get("rows_p1") or [])])
        words.update(x for x in re.split(r"[\s|,，、]+", txt) if len(x) >= 2)
    return words


def scan(cases: list[dict], project: str, requirement: str = "") -> tuple[list[dict], list[dict], dict]:
    """返回 (用例, 待澄清条目, 统计)。只标记不删，不改测试意图。"""
    routes = _routes(project)
    vcache: dict[str, set[str]] = {}
    stat = {"cases": 0, "quoted": 0, "action": 0, "ghost": 0, "words": {}}
    refs: dict[str, list[str]] = {}
    out: list[dict] = []
    for case in cases or []:
        case = dict(case)
        stat["cases"] += 1
        path = _locate(case.get("页面菜单"), routes)
        if path and path not in vcache:
            vcache[path] = vocab_of(project, path)
        words = vcache.get(path, set())
        blob = " ".join(str(case.get(k) or "")
                        for k in ("用例标题", "测试步骤", "预期结果"))
        ghosts: list[str] = []
        for q in _QUOTED.findall(blob):
            stat["quoted"] += 1
            if not is_action(q):
                continue                       # 数据值/文案，不按控件校验
            stat["action"] += 1
            if q in requirement or q in words:
                continue
            # 只认「预期词包含在真实词里」（更具体的说法才算有据）；反方向的
            # 「真实词是预期词的片段」证明不了什么——页面有「确认」不代表有
            # 「确认导入」（实测「确认导入」就是这样被放过的）。
            if any(q in w for w in words if len(w) >= 2):
                continue
            if q in ghosts:
                continue
            ghosts.append(q)
            stat["words"][q] = stat["words"].get(q, 0) + 1
            cid = str(case.get("用例编号") or "")
            if cid and cid not in refs.setdefault(q, []):
                refs[q].append(cid)
        if ghosts:
            stat["ghost"] += 1
            note = str(case.get("备注") or "").strip()
            tag = ("控件出处待确认：" + "、".join(f"「{g}」" for g in ghosts)
                   + "（需求与页面快照均未出现）")
            if tag not in note:
                case["备注"] = (note + "；" + tag).strip("；")
        out.append(case)
    items = [{"question": (f"用例引用的操作入口「{q}」在需求原文与真机页面快照中"
                           "均未出现，请确认该入口是否存在或实际名称是什么"),
              "ref": "、".join(refs.get(q, [])[:12]),
              "source": "control_ground"}
             for q in sorted(refs, key=lambda x: -stat["words"].get(x, 0))]
    stat["items"] = len(items)
    return out, items, stat


def notice(stat: dict) -> str:
    """一行留痕（写进交付审计）。"""
    words = stat.get("words") or {}
    top = "、".join(f"{k}×{v}" for k, v in
                    sorted(words.items(), key=lambda x: -x[1])[:5])
    return (f"控件名出处校验：引号词 {stat.get('quoted', 0)} 个，动作入口 "
            f"{stat.get('action', 0)} 个，查出无出处 {stat.get('ghost', 0)} 条用例"
            f"（{top or '无'}）→ 登记 {stat.get('items', 0)} 问")
