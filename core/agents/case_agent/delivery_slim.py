# -*- coding: utf-8 -*-
"""V3.2 七页交付稿：双列编号 + 页间可追溯（不写死项目/模块/页面词）。

把平台 10 列多 sheet 稿压成 7 页：人读编号「模块码-三位序号」在第一列、
V3.2 机器码在最后一列，中间全是给人看的内容。评审表 / 追溯表 / 待澄清清单
一律用人读编号引用；V3.2 码只留一列喂校验器。模块码与页面路径由调用方传
配置字典（数据文件），本模块不含任何业务词。

页间 join 键：用例编号(人读) / 关联流程(F-xx) / 关联待澄清(T-xx) / 流程编号 / 需求段落编号范围 / 维度依据编号。
"""
from __future__ import annotations

import json
import re
from collections import defaultdict
from pathlib import Path

import openpyxl

from core.agents.case_agent import sheets_v32 as _v32
from core.agents.case_agent import sheets_v32_delivery as _dv
from core.ui import menu_tree as _mt

SHEET_NAMES = ("文档信息", "用例明细", "核心流程", "需求追溯表",
               "用例评审表", "待澄清清单", "通用覆盖矩阵自检")
DETAIL_COLS = ("用例编号", "模块", "用例标题", "页面菜单", "前置条件",
               "测试步骤", "预期结果", "优先级", "类型", "关联流程",
               "关联待澄清", "备注", "测试结果", "截图", "V3.2码")
_TID = re.compile(r"T-\d{2}")
_UI = re.compile(r"UI-\d{3}")
_V32 = re.compile(r"[FLDCUXVPNRT ]-\d{2,}")


def load_map(path: str | Path) -> dict:
    """模块码 / 页面路径配置（业务词只在数据文件里，不进代码）。"""
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _read_table(wb, name: str) -> list[list[str]]:
    ws = wb[name]
    return [[str(ws.cell(r, c).value or "") for c in range(1, ws.max_column + 1)]
            for r in range(2, ws.max_row + 1)]


def _write(ws, cols: tuple[str, ...], rows: list[list], widths: dict) -> None:
    for c, h in enumerate(cols, 1):
        ws.cell(1, c, h)
    for r, row in enumerate(rows, 2):
        for c, v in enumerate((row + [""] * len(cols))[:len(cols)], 1):
            ws.cell(r, c, v)
    _dv.style(ws, cols, widths)


def page_path(module: str, cfg: dict) -> str:
    """三级路径：产品 > PRD 明示页面 > 功能点（去相邻重复段）。"""
    item = cfg["modules"].get(module)
    if not item: raise ValueError(f"模块未登记页面路径：{module}")
    return _mt.render_path(cfg.get("product"), item.get("page"), module)


def read_detail(src_wb, cfg: dict) -> list[dict]:
    """从平台稿的模块 sheet 读全部用例，补人读编号前的中间字段。"""
    rows: list[dict] = []
    for ws in src_wb.worksheets:
        if str(ws.cell(1, 1).value or "").strip() != "用例编号":
            continue
        head = [str(ws.cell(1, c).value or "").strip()
                for c in range(1, ws.max_column + 1)]
        for r in range(2, ws.max_row + 1):
            row = {h: str(ws.cell(r, c).value or "")
                   for c, h in enumerate(head, 1) if h}
            if not row.get("用例标题"):
                continue
            row["模块"] = ws.title
            row["V3.2码"] = row["用例编号"]   # 平台稿已在末步换成 §2 前缀号
            row["页面菜单"] = page_path(ws.title, cfg)
            row["类型"] = _v32.classify_v32(row)
            row["关联流程"] = row["V3.2码"] if row["V3.2码"].startswith("F-") else ""
            rows.append(row)
    return rows


def assign_human_ids(rows: list[dict], cfg: dict) -> dict[str, list[str]]:
    """模块内 001 起连续连编；缺码立即报错，不许退化成纯序号。"""
    seq: dict[str, int] = defaultdict(int)
    by_module: dict[str, list[str]] = defaultdict(list)
    for row in rows:
        item = cfg["modules"].get(row["模块"])
        if not item or not item.get("code"):
            raise ValueError(f"模块未登记模块码：{row['模块']}")
        seq[item["code"]] += 1
        row["用例编号"] = f"{item['code']}-{seq[item['code']]:03d}"
        by_module[row["模块"]].append(row["用例编号"])
    return dict(by_module)


def link_pending(rows: list[dict], src_wb, cfg: dict):
    """给每条 T-xx 找落点用例，返回 (清单 3 列行, tid→人读编号集合)。

    优先用正文里已回写的 T-xx 引用（最硬的链）；清单原文里的平台号、模块名、
    用例标题作补充。维度/方法级缺口没有单一对应检查点时，落到受影响模块的
    代表用例，并在文档信息页写明这条口径，不假装它只影响某一行。
    """
    by_ui, by_module, by_v32 = {}, defaultdict(list), {}
    for row in rows:
        m = re.search(r"平台编号：(UI-\d{3})", str(row.get("备注") or ""))
        if m:
            by_ui[m.group(1)] = row["用例编号"]
        by_module[row["模块"]].append(row["用例编号"])
        by_v32[row["V3.2码"]] = row["用例编号"]
    modules = list(by_module)
    out: list[list[str]] = []
    links: dict[str, list[str]] = {}
    for tid, question, ref in _read_table(src_wb, "待澄清清单"):
        found: list[str] = []
        for row in rows:                                  # ① 正文引用
            blob = str(row.get("备注") or "") + str(row.get("前置条件") or "")
            if tid in _TID.findall(blob):
                found.append(row["用例编号"])
        for ui in _UI.findall(ref):                       # ② 平台号反查
            if ui in by_ui:
                found.append(by_ui[ui])
        if "页面菜单层级" in ref:                           # ③ 菜单名影响整模块
            found += by_module.get(ref.split("·", 1)[-1].strip(), [])
        frag = ref.split("-", 1)[-1].split("（")[0].strip() if "-" in ref else ""
        if frag and len(frag) > 6:                         # ④ 标题片段
            found += [r["用例编号"] for r in rows if frag in r["用例标题"]]
        named = [m for m in modules if m in ref + question]
        if not found and named:                           # ⑤ 维度级：代表用例
            found = [by_module[m][0] for m in named]
        if not found:                                     # ⑥ 兜底代表用例
            found = [rows[0]["用例编号"]]
        ids = sorted(set(found))
        links[tid] = ids
        out.append([tid, question, "、".join(ids)])
    return out, links


def _flow_links(rows: list[dict], src_wb) -> int:
    """关联流程只认核心流程页「所属模块」列，不臆造流程分段。

    主流程用例挂自己的 F-xx；其余正向检查点挂该模块首个流程号；
    边界/权限/口径类与无核心流程的模块写「—」（独立校验）。
    """
    mod2fid: dict[str, str] = {}
    for fid, _name, module, _tree in _read_table(src_wb, "核心流程"):
        mod2fid.setdefault(module.strip(), fid.strip())
    for r in rows:
        if r["V3.2码"].startswith("F-"):
            r["关联流程"] = r["V3.2码"]
        elif r["类型"] == "functional" and r["模块"] in mod2fid:
            r["关联流程"] = mod2fid[r["模块"]]
        else:
            r["关联流程"] = "—"
    return sum(r["关联流程"] != "—" for r in rows)


def _detail_rows(rows: list[dict], links: dict[str, list[str]]) -> list[list]:
    out = []
    for row in rows:
        tids = [t for t, ids in links.items() if row["用例编号"] in ids]
        row["关联待澄清"] = "、".join(tids) or "—"
        m = re.search(r"平台编号：(UI-\d{3})", str(row.get("备注") or ""))
        row["_ui"] = m.group(1) if m else ""
        out.append([row.get(c, "") for c in DETAIL_COLS])
    return out


def _review_rows(rows: list[dict], cfg: dict) -> list[list]:
    out = []
    for row in rows:
        # 评审表「名称」与明细「页面菜单」同源：三级路径、标题内 > 压平成原子
        path = _mt.render_path(
            cfg["product"], cfg["modules"][row["模块"]]["page"], row["用例标题"])
        tag = f"{row['模块']} / 平台编号：{row.get('_ui') or ''}"
        out.append([row["用例编号"], path, row.get("优先级", ""),
                    row["类型"], tag, row["V3.2码"]])
    return out


def _trace_rows(rows: list[dict], src_wb, cfg: dict) -> list[list]:
    """需求段落 → 人读编号区间；无独立章节的段落明写归属，不编造章节号。"""
    by_module: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        by_module[row["模块"]].append(row)
    seg: dict[str, str] = {}
    for old in _read_table(src_wb, "需求追溯表"):
        m = re.search(r"映射到模块「([^」]+)」", old[2])
        if m:
            seg[m.group(1)] = old[0].strip()
    rows_out: list[list] = []
    for module, group in by_module.items():
        first, last = group[0]["用例编号"], group[-1]["用例编号"]
        span = first if first == last else f"{first}~{last}"
        if module in seg:
            title, extra = seg[module], ""
        else:
            item = cfg["无独立章节的模块"][module]
            title, extra = f"（无独立章节）· {item['label']}", item["note"] + "；"
        machines = "、".join(g["V3.2码"] for g in group[:3])
        note = (f"{extra}{len(group)} 条检查点（{span}）；机器码 {machines} 起，"
                "全表见「用例明细」V3.2码列")
        rows_out.append([title, span, note])
    return rows_out


def _matrix_rows(rows: list[dict], src_wb) -> list[list]:
    """矩阵备注写具体人读编号，不再写「命中 N 条」。"""
    dims = {d[0]: d[2] for d in _v32._MATRIX_DIMS}
    by_v32 = {r["V3.2码"]: r["用例编号"] for r in rows}
    out = []
    for code, trig, status, note in _read_table(src_wb, "通用覆盖矩阵"):
        letter = code.split()[0]
        if status == "已覆盖":
            kws = dims.get(letter) or _v32._NFR_KWS
            ids = [r["用例编号"] for r in rows
                   if _v32._hit(_v32._blob(r), kws)]
            note = "依据：本批检查点 " + "、".join(ids)
        else:
            note = _V32.sub(lambda m: by_v32.get(m.group(0), m.group(0)), note)
        out.append([code, trig, status, note])
    return out


def _doc_rows(src_wb, cfg: dict, n_pending: int) -> list[list]:
    """项目化措辞一律从 cfg["doc_notes"] 取；缺省用不含项目词的通用表述。"""
    notes = cfg.get("doc_notes") or {}
    d_structure = ("7 页交付：文档信息 / 用例明细（模块合一）/ 核心流程 / 需求追溯表 / "
                   "用例评审表 / 待澄清清单 / 通用覆盖矩阵自检；页间以人读编号、F-xx、T-xx 双向追溯")
    d_version = "skills V3.2 · 7 页交付稿；「用例明细」15 列（人读编号第一列、V3.2码最后列）"
    d_page = "每模块「页面/Tab」层优先取 PRD 原文页名；无明示出处时沿用用例稿模块名（有出处）并登记待澄清，不编页面名"
    d_flow = ("核心流程页只取项目已配置的端到端主流程：主流程检查点挂精确 F-xx，其余正向检查点"
              "按该页「所属模块」列挂本模块首个流程号；边界/权限/口径类与无核心流程的模块"
              "写「—」（独立校验，不挂流程），不以模块名臆造流程分段")
    out = []
    for k, v in _read_table(src_wb, "文档信息"):
        if k == "结构说明":
            v = notes.get("structure", d_structure)
        elif k == "待澄清汇总":
            v = f"{n_pending} 问（逐条见「待澄清清单」，用例明细「关联待澄清」列可反查）"
        elif k == "生成版本":
            v = notes.get("version", d_version)
        out.append([k, v, ""])
    out += [
        ["编号说明", "第一列为人读编号「模块码-三位序号」（模块内 001 起连续）；"
         "最后一列 V3.2码 为机器聚合列，两列一一对应，双向可查", "§2 / 用户 15:27 列序定稿"],
        ["页面路径出处", notes.get("page_source", d_page), cfg["requirement"]],
        ["关联用例口径", "待澄清清单「关联用例」列用人读编号；维度级/方法级缺口"
         "没有单一对应检查点时，落受影响模块的代表用例", "页间追溯自检第 3 条"],
        ["关联流程口径", notes.get("flow_rule", d_flow), "核心流程页 所属模块列"],
        ["关联待澄清口径", "有产品待答项写 T-xx（多个用顿号），与待澄清清单「关联用例」"
         "双向闭合；无待答项写「—」，空着和「不适用」是两回事", "页间追溯自检第 3、9 条"],
    ]
    for kind, summary, source in _read_table(src_wb, "知识库检索摘要"):
        out.append([f"检索摘要·{kind}", summary, source])
    return out


def convert(src_wb, cfg: dict):
    """平台稿 → 7 页交付稿；返回 (新工作簿, 用例行, 待澄清链接)。"""
    rows = read_detail(src_wb, cfg)
    by_module = assign_human_ids(rows, cfg)
    pending_rows, links = link_pending(rows, src_wb, cfg)
    _flow_links(rows, src_wb)
    detail = _detail_rows(rows, links)
    review = _review_rows(rows, cfg)
    trace = _trace_rows(rows, src_wb, cfg)
    matrix = _matrix_rows(rows, src_wb)

    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    _write(wb.create_sheet("文档信息"), ("项目", "内容", "来源"),
           _doc_rows(src_wb, cfg, len(pending_rows)),
           {"项目": 22, "内容": 76, "来源": 34})
    _write(wb.create_sheet("用例明细"), DETAIL_COLS, detail,
           {"用例编号": 13, "模块": 24, "用例标题": 44, "页面菜单": 46,
            "前置条件": 40, "测试步骤": 56, "预期结果": 56, "优先级": 10,
            "类型": 20, "关联流程": 12, "关联待澄清": 18, "备注": 32,
            "测试结果": 12, "截图": 12, "V3.2码": 12})
    _write(wb.create_sheet("核心流程"),
           ("流程编号", "名称", "所属模块", "步骤树（操作 → 预期）"),
           _read_table(src_wb, "核心流程"),
           {"流程编号": 12, "名称": 46, "所属模块": 24, "步骤树（操作 → 预期）": 90})
    _write(wb.create_sheet("需求追溯表"),
           ("需求段落/标题", "用例编号范围", "覆盖说明"), trace,
           {"需求段落/标题": 62, "用例编号范围": 24, "覆盖说明": 76})
    _write(wb.create_sheet("用例评审表"),
           ("编号", "名称", "优先级", "类型", "标签", "V3.2码"), review,
           {"编号": 13, "名称": 74, "优先级": 10, "类型": 20, "标签": 42, "V3.2码": 12})
    _write(wb.create_sheet("待澄清清单"),
           ("编号", "待确认问题", "关联用例"), pending_rows,
           {"编号": 10, "待确认问题": 88, "关联用例": 56})
    _write(wb.create_sheet("通用覆盖矩阵自检"),
           ("维度", "本技能是否触发", "已覆盖/待澄清", "备注"), matrix,
           {"维度": 24, "本技能是否触发": 14, "已覆盖/待澄清": 18, "备注": 110})
    return wb, rows, links, by_module


__all__ = ["load_map", "page_path", "read_detail", "assign_human_ids",
           "link_pending", "convert", "SHEET_NAMES", "DETAIL_COLS"]
