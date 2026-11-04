"""上传数据绑定：哪条用例当参数化载体、上传行怎么落文件名。

从 `script_generator` 拆出（单文件 ≤300 行约定）。两块逻辑互相独立于生成主流程，
但都直接决定「跑的是哪份数据」——错配数据会让断言假通过或假失败，比 TODO 难查，
所以规则集中放这里并附真机病史。

- `param_targets`：每模块只挑 1 条主流程用例做 `@parametrize(batch_file)`；
- `apply_upload`：把翻译层留下的 `UPLOAD_TOKEN` 换成真实文件表达式。
"""

from __future__ import annotations

from core.ui import data_files as _df

__all__ = ["param_targets", "apply_upload"]


def param_targets(items: list[dict], plan: dict) -> dict[str, int]:
    """每模块只选 1 条「主流程」上传用例做 parametrize（优先标题含【正向】）。

    刻意只选一条：一个模块常有六七条上传用例（空值/非法/超限…），全部参数化
    会让实例数相乘爆炸，且非主流程用例本来就不该跑「正向」数据。其余上传用例
    按标题场景绑定单个文件，同场景文件缺失时留 DATA_PATH + TODO。
    """
    best: dict[str, int] = {}
    for i, it in enumerate(items):
        # 空值/超限用例自绑特殊文件，当载体=把自己的数据换掉（2026-10-29 test_39 实测）
        if not it["upload"] or _df.scenario(it["title"]) in ("empty", "overflow"):
            continue
        info = plan.get(it["module"]) or {}
        if info.get("source") != "project" or len(info.get("files") or []) < 2:
            continue
        # 标题点名了具体数据场景（「模板开始时间为空」↔「…-开始时间为空-异常.xlsx」，
        # 公共子串 ≥4 字）→ 它只能跑自己那份数据，当载体等于拿正向文件去验异常预期，
        # 其余参数实例必假失败（run 20261029-202617 同一条用例 4 个实例 2 红 2 绿）。
        if any(_df._affinity(f, it["title"]) >= 4 for f in info["files"]):
            continue
        m = it["module"]
        if m not in best or ("正向" not in items[best[m]]["title"] and "正向" in it["title"]):
            best[m] = i
    return best


def apply_upload(body: str, expr: str, note: str = "") -> str:
    """把步骤翻译留下的 UPLOAD_TOKEN 换成真实文件表达式（仅上传行追加 TODO）。"""
    out = []
    for ln in body.splitlines():
        if _df.UPLOAD_TOKEN in ln:
            ln = ln.replace(_df.UPLOAD_TOKEN, expr) + note
        out.append(ln)
    return "\n".join(out)
