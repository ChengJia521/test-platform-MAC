# -*- coding: utf-8 -*-
"""前置条件的形态整形（2026-11-06，从 pre_cond 拆出让它留在 300 行内）。

三个纯函数，职责只有「把前置文本理顺」，不做任何事实判断：

- `split_merged`  把「一行里挤了两项」的前置拆成两行；
- `renumber`      编号行按出现顺序重排 1..N；
- `drop_dup_supp` 删掉与编号行重复的「补充：…」。

要素标签识别（`label_of` / `is_elem_row`）也在这里：`_missing` 与
`drop_dup_supp` 都按「行首标签认要素」，判据只有一份。
"""

from __future__ import annotations

import re

__all__ = ["split_merged", "renumber", "drop_dup_supp", "normalize_legacy",
           "label_of", "is_elem_row", "LABELS"]

# 行首标签：`1. 环境与版本：…` → 「环境与版本」。按标签认要素，不按关键词全文搜。
# 全文搜会把别项的行算进来（实测「数据起始状态：…不依赖**环境**既有数据」这句
# 让「环境与版本」这一项永远查得到、永远不算缺——而那一行其实写着「未登记」）。
_LABEL = re.compile(r"^\s*(?:\d+[、.]\s*)?([^：:]{2,14})[：:]")
LABELS = {
    "账号与角色": ("账号", "账户", "角色", "登录", "用户"),
    "数据起始状态": ("数据", "前置数据"),
    "环境与版本": ("环境", "版本"),
    "入口路径": ("入口", "路径", "导航"),
}


def label_of(row: str) -> str:
    m = _LABEL.match(str(row or ""))
    return m.group(1).strip() if m else ""


def is_elem_row(row: str, key: str) -> bool:
    lab = label_of(row)
    return bool(lab) and any(w in lab for w in LABELS.get(key, ()))


_NUM = re.compile(r"^\s*\d+\s*[、.．)）]\s*")
# 行中间又冒出一个编号：`1. 使用 user_001 账号登录平台 2. 该账号具备「X」菜单权限`
# ——模型把两项写进了同一行（2026-11-06 交付评审实测 12 条）。只认「空格 + 数字 +
# 点/顿号 + 空格 + 汉字或引号」，避开「取值 5. 5」「08:00」这类正常内容。
_MERGED_NUM = re.compile(r"[ \t\u3000]+(?=\d{1,2}[、.．]\s*[\u4e00-\u9fa5「『])")


def split_merged(pre: str) -> str:
    """把「一行里挤了两项」的前置条件拆成两行（只对已经有编号的行生效）。"""
    out: list[str] = []
    for r in str(pre or "").splitlines():
        if not _NUM.match(r):
            out.append(r)
            continue
        out.extend(p for p in _MERGED_NUM.split(r) if p.strip())
    return "\n".join(out)


def renumber(pre: str) -> str:
    """编号行按出现顺序重排 1..N（2026-11-06）。

    模型写的前置条件常自己编号，且会写重：实测一条用例里出现两个「2.」
    （「2. 该账号具备…」与「2. 数据起始状态…」），第 4 项直接消失。评审读的
    时候会以为漏了一项，而审计只看四要素齐不齐，判它合规——这种"看着齐、
    读着乱"的格子比缺项更费口舌。不带编号的行原样留着（可能是模型的补充说明）。
    """
    out, n = [], 0
    for r in split_merged(pre).splitlines():
        m = _NUM.match(r)
        if m:
            n += 1
            out.append(f"{n}. " + r[m.end():])
        else:
            out.append(r)
    return "\n".join(out)


# 「1. 已登录并进入「X」页。」这类首行没有要素标签，却含「进入」二字，
# 会被关键词兜底判成「入口路径已有」——于是四要素永远补不齐，执行人还是
# 不知道用谁的账号、从哪个菜单进。只认整行严格匹配，自由格式一律不碰。
_LEGACY = re.compile(
    r"^\s*(?:\d+\s*[、.]\s*)?已登录并进入\s*[「『]?([^」』]{1,40})[」』]?\s*页[。.]?\s*$")


def normalize_legacy(pre: str, entry_text: str) -> str:
    """把旧句式首行**就地**换成四要素的「入口路径」标签行。

    交给调用方传 `build()` 产出的入口行，本函数不做任何事实判断；只换第一条
    严格命中的行（幂等：换完那行带标签，不会再命中）。带要素标签或夹带其它
    信息的自由格式不动——宁可留着，也不替模型重写它写对的内容。
    """
    line = str(entry_text or "").strip()
    if not line:
        return pre
    rows, done = [], False
    for r in str(pre or "").splitlines():
        if not done and _LEGACY.match(r) and not label_of(r):
            num = re.match(r"^\s*(\d+\s*[、.])", r)
            rows.append((num.group(1) + " " if num else "") + line)
            done = True
        else:
            rows.append(r)
    return "\n".join(rows)


def drop_dup_supp(pre: str) -> str:
    """删掉与编号行重复的「补充：…」。

    早先版本把缺项追加成「补充：账号与角色：…」，下一次自愈又会把编号行也改成
    同一个值 —— 一个格子里两套一样的账号，读者照样看懵。按「编号行已覆盖该要素」
    判重：只有该要素**没有**编号行时，补充句才有存在价值。
    """
    rows = [r for r in str(pre or "").splitlines() if r.strip()]
    numbered = [r for r in rows if not r.lstrip().startswith("补充")]
    keep = []
    for r in rows:
        if not r.lstrip().startswith("补充"):
            keep.append(r)
            continue
        body = r.lstrip()[len("补充"):].lstrip("：: ")
        if any(is_elem_row(body, key)
               and any(is_elem_row(n, key) for n in numbered) for key in LABELS):
            continue
        keep.append(r)
    return "\n".join(keep)
