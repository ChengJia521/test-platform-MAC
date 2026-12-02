"""生成稿的命名、归档与清理（从 case_jobs 拆出，控制单文件体量）。

三件事都不碰任务调度，只对「文件」动手：子集稿改名带章节名、同日稿在重跑前
挪到 -备份-<ts>.xlsx、归档只留最近若干份。2026-12-02 的覆盖事故让这三条成为
必需（`--units 4.7` 曾把 1084 条的全量稿覆盖成 27 条且无备份）。
"""

from __future__ import annotations

import os
import re
import time

from web.job_store import _append_steps


def scoped_name(path: str, job: dict) -> str:
    """章节子集生成的文件名带上章节名，别和全量稿同名。

    自动名只有「项目-类型-日期」，单章实验稿和全量稿长得一模一样，
    用户根本分不出哪份是哪个（2026-12-02 覆盖事故的根因之一）。
    """
    if not path or not os.path.exists(path):
        return path
    keys = [str(k) for k in (job.get("keys") or []) if str(k).strip()]
    if not keys:
        return path
    titles = {str(k): str(v) for k, v in (job.get("unit_titles") or {}).items()}
    names: list[str] = []
    for k in keys:
        unit = ".".join(k.split(".")[:-1]) if "." in k else k
        name = titles.get(unit) or titles.get(k) or unit
        if name and name not in names:
            names.append(name)
    if not names:
        return path
    tag = "、".join(names[:2]) + (f"等{len(names)}章" if len(names) > 2 else "")
    tag = re.sub(r'[\\/:*?"<>|]', "", tag)[:40]
    base, ext = os.path.splitext(path)
    dest = f"{base}-{tag}{ext}"
    i = 2
    while os.path.exists(dest):
        dest = f"{base}-{tag}-{i}{ext}"
        i += 1
    try:
        os.replace(path, dest)
        for side in (".postprocess.json", ".sixdims.json"):
            if os.path.exists(path + side):
                os.replace(path + side, dest.replace(".xlsx", "") + side)
        return dest
    except OSError:
        return path


def prune_archives(dest: str, keep_days: int = 7, floor: int = 5) -> None:
    """归档无限增长：只删 7 天前、且同名前缀还剩至少 floor 份的那些。"""
    base, ext = os.path.splitext(dest)
    pat = re.compile(re.escape(os.path.basename(base)) + r"-备份-\d{8}-\d{6}"
                     + re.escape(ext) + "$")
    folder = os.path.dirname(dest) or "."
    try:
        olds = sorted((os.path.getmtime(os.path.join(folder, f)), f)
                      for f in os.listdir(folder) if pat.match(f))
    except OSError:
        return
    cutoff = time.time() - keep_days * 86400
    for mtime, f in olds:
        if len(olds) <= floor:
            break
        if mtime < cutoff:
            try:
                os.remove(os.path.join(folder, f))
                olds.pop(0)
            except OSError:
                pass


def backup_same_day_draft(jid: str, project: str, kind: str) -> None:
    """单章/子集重跑前，把同名的全日稿挪到 -备份-<ts>.xlsx。

    自动名只有「项目-类型-日期」，子集重跑会整份覆盖当天的全量稿
    （2026-12-02 实测：--units 4.7 覆盖了 1084 条的全量实验稿）。原文
    已挪走就不再动，失败只记日志——备份是增益，不许拖垮生成。
    """
    from core import store
    dest = os.path.join(store.sub_dir(project, f"cases/{kind}"),
                        store.case_filename(project, store.today(), kind) + ".xlsx")
    if not os.path.exists(dest):
        return
    ts = time.strftime("%Y%m%d-%H%M%S")
    archived = dest.replace(".xlsx", f"-备份-{ts}.xlsx")
    try:
        os.replace(dest, archived)
        # 记账文件跟着稿走：只剩主稿、记账描述的是另一份内容时，
        # 比没有记账更容易骗人（2026-12-02 覆盖事故后留下了假账）。
        for side in (".postprocess.json", ".sixdims.json"):
            if os.path.exists(dest + side):
                os.replace(dest + side, archived.replace(".xlsx", "") + side)
        _append_steps(jid, [f"[备份] 重跑前，已把同日稿挪到 -备份-{ts}.xlsx"])
    except OSError as e:
        _append_steps(jid, [f"[备份] 跳过：{e}"])
    prune_archives(dest)
