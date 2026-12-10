# -*- coding: utf-8 -*-
"""V3.2 七页交付的通用入口：换项目只换参数，不改代码。

最小跑法（只要一份 10 列用例稿）：
    env -u PYTHONPATH .venv/Scripts/python.exe scripts/deliver_v32.py \
        --project 新项目 --input path/to/cases.xlsx

带上 PRD 与项目适配配置（页面出处、模块码、单条补丁全在配置文件里）：
    ... scripts/deliver_v32.py --config docs/collab/samples/v32-project-config-*.json

不覆盖源文件：默认输出 `<输入名>-v32.xlsx`；不写真值、不编页面名，缺的输入
一律登记成 T-xx 待澄清。产物链：xlsx → md → 页间追溯自检 → Step 6 校验。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE))

from core.agents.case_agent import delivery_answers as dans  # noqa: E402
from core.agents.case_agent import delivery_map as dmap  # noqa: E402
from core.agents.case_agent import delivery_pipeline as pipe  # noqa: E402
from core.agents.case_agent import spec_io  # noqa: E402


def _p(value: str, root: Path) -> str:
    """配置里的相对路径按仓库根解析；绝对路径原样用。"""
    if not value:
        return ""
    p = Path(value)
    return str(p if p.is_absolute() else root / p)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="通用 V3.2 交付管线")
    ap.add_argument("--config", default="", help="项目适配配置 json（路径/字段/补丁）")
    ap.add_argument("--project", default="", help="项目名")
    ap.add_argument("--input", default="", help="标准 10 列用例 xlsx")
    ap.add_argument("--prd", default="", help="PRD 原文（纯文本/markdown）")
    ap.add_argument("--map", default="", help="已有模块码/页面路径表 json")
    ap.add_argument("--out", default="", help="输出 xlsx（缺省 <输入名>-v32.xlsx）")
    ap.add_argument("--md", default="", help="输出 Markdown")
    ap.add_argument("--product", default="", help="产品名（页面路径第一级）")
    ap.add_argument("--version", default="", help="需求版本")
    ap.add_argument("--model", default="", help="生成模型名")
    ap.add_argument("--source-doc", default="", help="依据需求文档名")
    ap.add_argument("--env-note", default="", help="前置条件里的环境口径")
    ap.add_argument("--no-md", action="store_true", help="不导 Markdown")
    ap.add_argument("--no-check", action="store_true", help="不跑页间追溯自检")
    ap.add_argument("--no-validator", action="store_true", help="不跑 Step 6")
    ap.add_argument("--keep-mid", action="store_true", help="保留中间稿便于排查")
    ap.add_argument("--allow-conditional", action="store_true",
                    help="交付门禁仍有条目级阻断时也返回 0（有条件交付）")
    ap.add_argument("--questions-import", default="",
                    help="导入填好的追问文档（产品答复）后重新交付")
    ap.add_argument("--questions-export", default="",
                    help="交付后导出追问文档供需求方填写")
    a = ap.parse_args(argv)

    conf: dict = {}
    if a.config:
        conf = json.loads(Path(_p(a.config, BASE)).read_text(encoding="utf-8"))

    def pick(cli: str, key: str, default: str = "") -> str:
        return cli or str(conf.get(key) or default)

    project = pick(a.project, "project")
    src = Path(_p(pick(a.input, "input"), BASE))
    if not project or not src.exists():
        ap.error("需要 --project 和存在的 --input（或由 --config 提供）")
    prd_file = Path(_p(pick(a.prd, "prd"), BASE)) if pick(a.prd, "prd") else None
    prd_text = (prd_file.read_text(encoding="utf-8")
                if prd_file and prd_file.exists() else "")
    out = Path(_p(pick(a.out, "out"), BASE)) if pick(a.out, "out") else \
        src.with_name(src.stem + "-v32.xlsx")
    md = Path(_p(pick(a.md, "md"), BASE)) if pick(a.md, "md") else None
    mapf = Path(_p(pick(a.map, "map"), BASE)) if pick(a.map, "map") else \
        out.with_name(out.stem.replace("-v32", "") + "-map.json")

    cases = spec_io.read_workbook(str(src))
    modules = sorted({str(c.get("模块") or "") for c in cases
                      if str(c.get("模块") or "").strip()})
    cfg, gaps = dmap.load_or_build(
        mapf, project, modules, prd_text,
        product=pick(a.product, "product") or project,
        requirement=pick(a.prd, "prd") or "")
    notes = dict(conf.get("doc_notes") or {})
    if notes:
        cfg["doc_notes"] = {**(cfg.get("doc_notes") or {}), **notes}
    dmap.save(cfg, mapf)

    if a.questions_import:  # 先落答复：台账闭环 + answers 落盘，交付时直接销号
        st = dans.import_answers(project, _p(a.questions_import, BASE))
        print(f"[questions] 导入答复：已给口径 {st['closed']} 条 / 不适用 "
              f"{st['na']} 条 / 新增记录 {st['new']} 条 / 仍待答 {st['still_open']} 条")

    rep = pipe.run(
        src, out, cfg, project=project, prd_text=prd_text,
        product=pick(a.product, "product"), version=pick(a.version, "version"),
        model=pick(a.model, "model"),
        source_doc=pick(a.source_doc, "source_doc"),
        env_note=pick(a.env_note, "env_note"),
        patches=list(conf.get("patches") or []), gaps=gaps,
        add_cases=list(conf.get("add_cases") or []) or None,
        pending_extra=list(conf.get("pending_extra") or []) or None,
        md_path=md, map_path=mapf, do_md=not a.no_md,
        do_check=not a.no_check, do_validator=not a.no_validator,
        keep_mid=a.keep_mid)

    print(f"[deliver] 项目 {project} / 源稿 {src.name} / 模块 {len(modules)} 个")
    print(f"[deliver] 交付 {Path(rep['out']).name}：{rep['cases']} 条 / "
          f"{len(rep['modules'])} 组 / 待澄清 {rep['pending']} 问")
    print(f"[deliver] 配置 {Path(rep['map']).name}；Markdown {Path(rep['md']).name}")
    print(f"[deliver] 缺输入登记 {len(gaps)} 条；正文修复留痕 {len(rep['evidence'])} 处")
    for e in rep["evidence"][:8]:
        print("   ", e[:110])
    for k in ("trace", "validator", "export"):
        if k in rep["checks"]:
            print(f"[deliver] {k} exit={rep['checks'][k]}")
            for line in rep["checks"].get(k + "_tail") or []:
                print("   ", str(line)[:150])
    if a.questions_export:
        total, open_n = dans.export_doc(project, _p(a.questions_export, BASE),
                                        only=rep.get("pending_texts"))
        print(f"[questions] 追问文档已导出：{total} 条（未闭环 {open_n} 条）")
    bad = [k for k in ("trace", "export") if rep["checks"].get(k)]
    # 交付门禁是出口：还有条目级阻断就非 0，否则不可交付的批次照样 exit 0
    if rep.get("gate_open") and not a.allow_conditional:
        bad.append("gate")
        print("[deliver] 交付门禁未清空：仍有条目级阻断"
              "（确认可带病交付时加 --allow-conditional）")
    if rep["checks"].get("validator") == 1:  # step6 的 exit 1 = P0 阻塞
        bad.append("validator P0")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
