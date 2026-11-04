#!/usr/bin/env python3
"""从需求文本直接跑用例生成，落库到项目 cases 目录（命令行版「用例生成」）。

为什么复用 `web.case_jobs` 而不是直接调 `case_agent.graph.run`：那条路是「整份
需求一次性喂模型」，实测会撞上游网关的 ~190s 单请求窗口——1.2 万字需求第 2 轮
直接 504，降级模型抢产出，条数掉一半。`case_jobs` 才是平台的正规链路：按小标题
切成 ~1000 字符的块并发生成、合并重写、剔除缺标题条目、跑 P0 体检。CLI 没有理由
再实现一遍，也没理由绕开它。

    python scripts/gen_cases.py --prd data/tmp/req.md --project <项目名> [--ver 1022]

产出：`data/projects/<项目>/cases/ui/<项目>-UI测试用例-<时间戳>.xlsx`
"""

from __future__ import annotations

import argparse
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

# .env 加载：venv 没装 python-dotenv，与 start.py / eval_universality 同一套手写兜底。
# 命令行入口不做这一步，模型调用会以「key_env 未设置」直接抛。
_env_file = os.path.join(ROOT, ".env")
if os.path.exists(_env_file):
    for _ln in open(_env_file, encoding="utf-8", errors="replace"):
        _ln = _ln.strip()
        if _ln and not _ln.startswith("#") and "=" in _ln:
            _k, _v = _ln.split("=", 1)
            os.environ.setdefault(_k.strip(), _v.strip())


def _tail(job: dict, n: int = 12) -> list[str]:
    steps = job.get("steps") or job.get("log") or []
    out = []
    for s in steps[-n:]:
        out.append(str(s)[:240])
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="跑一次用例生成（分批并发，与 web 同链路）")
    ap.add_argument("--prd", required=True, help="需求文本（md/txt），双文档拼好的")
    ap.add_argument("--project", required=True)
    ap.add_argument("--ver", default="", help="版本号，写进附加 sheet")
    ap.add_argument("--kind", default="ui")
    ap.add_argument("--timeout", type=int, default=2400, help="整体等待上限（秒）")
    args = ap.parse_args()

    with open(args.prd, encoding="utf-8") as f:
        req = f.read()
    if len(req.strip()) < 50:
        print(f"[gen] 需求文本过短（{len(req.strip())} 字），先确认解析是否成功")
        return 2

    from core.agents.case_agent.prompt import needs_dual_doc
    from core.generator.batch_split import split_requirement
    from web import case_jobs, job_store

    chunks = split_requirement(req)
    print(f"[gen] 项目={args.project} 输入={len(req)} 字 "
          f"双文档={needs_dual_doc(req)} 切块={len(chunks)}", flush=True)

    jid = case_jobs.create(project=args.project, kind=args.kind, requirement=req,
                           doc=os.path.basename(args.prd), ver=args.ver)
    print(f"[gen] job={jid} 已启动", flush=True)

    t0 = time.time()
    seen = 0
    while time.time() - t0 < args.timeout:
        job = job_store.get(jid) or {}
        steps = job.get("steps") or []
        for s in steps[seen:]:
            print("  " + str(s)[:240], flush=True)
        seen = len(steps)
        if job.get("status") in ("done", "error"):
            break
        time.sleep(1.5)
    else:
        print(f"[gen] 等待超时（{args.timeout}s），任务仍在后台")
        return 3

    job = job_store.get(jid) or {}
    for s in (job.get("steps") or [])[seen:]:
        print("  " + str(s)[:240], flush=True)

    dt = time.time() - t0
    if job.get("status") == "error":
        print(f"[gen] 失败 {dt:.1f}s：{job.get('error')}")
        return 1
    q = job.get("quality") or {}
    print(f"[gen] 完成 {dt:.1f}s 用例={job.get('count')} "
          f"结束原因={job.get('end_reason')} 文件={job.get('draft_file')}")
    if q:
        # 生成期带的是**格式自检**（check_batch：total/clean/flagged），不是基准台
        # 的「总分/八维」——两套口径不能共用一个键名去读，否则永远打印 None。
        if "总分" in q:
            print(f"[gen] 质量分={q.get('总分')} 八维={q.get('8维覆盖')} "
                  f"可执行={q.get('可执行性')} 臆造={len(q.get('真臆造') or [])}")
        else:
            bad = q.get("by_rule") or {}
            print(f"[gen] 格式自检={q.get('clean')}/{q.get('total')} 条合规"
                  + (f"，违规规则 {bad}" if bad else "，无违规"))
    return 0 if job.get("count") else 1


if __name__ == "__main__":
    raise SystemExit(main())
