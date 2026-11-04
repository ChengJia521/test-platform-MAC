# -*- coding: utf-8 -*-
"""一次性运维工具：清洗 review_rules.json 里历史遗留的「不要再生成」规则。

背景（2026-10-26 确认 3）：
  打回语义修复前的蒸馏逻辑会把同类打回归纳成「『X』类场景不要再生成：原因…」，
  导致该类场景被永久跳过、覆盖缺失。生成侧已改为「生成时必须满足：原因…」，
  但历史规则仍以旧文案留在规则库里、照样注入 prompt，只靠 prompt 的优先级
  条款压制。本脚本把库里旧文案原地改写成修正语义，保留原因与统计字段。

用法（可复跑，幂等）：
    python scripts/clean_old_regen_rules.py

行为：
  1. 读 data/kb/review_rules.json；
  2. 找 rule 文本含「不要再生成」的条目；
  3. 把「『关键词』类场景不要再生成：原因…」改写为
     「『关键词』类场景生成时必须满足：原因…」（其余字段不动）；
  4. 写入前备份为 review_rules.json.bak-YYYYMMDD（同目录）；
  5. 打印改写清单（章节 / 关键词 / 原文 / 新文）。

本脚本是一次性运维工具，不进入生成链路代码。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RULES_PATH = os.path.join(ROOT, "data", "kb", "review_rules.json")

BAD = "不要再生成"
GOOD = "生成时必须满足"
# 「『关键词』类场景不要再生成」→「『关键词』类场景生成时必须满足」。
# 只动这个固定短语，原因部分原样保留。
PATTERN = re.compile(r"类场景" + re.escape(BAD))


def main() -> int:
    if not os.path.exists(RULES_PATH):
        print(f"规则库不存在：{RULES_PATH}")
        return 1
    with open(RULES_PATH, encoding="utf-8") as f:
        rules = json.load(f)

    hits = [r for r in rules if BAD in str(r.get("rule", ""))]
    if not hits:
        print("没有含「不要再生成」的规则，无需清洗。")
        return 0

    for r in hits:
        r["rule"] = PATTERN.sub(f"类场景{GOOD}", str(r["rule"]))

    bak = RULES_PATH + ".bak-" + time.strftime("%Y%m%d")
    shutil.copyfile(RULES_PATH, bak)

    with open(RULES_PATH, "w", encoding="utf-8") as f:
        json.dump(rules, f, ensure_ascii=False, indent=2)

    print(f"已备份：{bak}")
    print(f"改写 {len(hits)} 条：")
    for r in hits:
        print(f"- 章节 {r.get('chapter', '') or '（空）'} / "
              f"关键词 {r.get('keyword', '') or '（无）'}")
        print(f"  原文：{r['rule'].replace(GOOD, BAD)}")
        print(f"  新文：{r['rule']}")

    # 自验：写回的文件里不应再有旧文案。
    with open(RULES_PATH, encoding="utf-8") as f:
        after = json.load(f)
    left = sum(1 for r in after if BAD in str(r.get("rule", "")))
    print(f"清洗后残留「{BAD}」条数：{left}")
    return 0 if left == 0 else 2


if __name__ == "__main__":
    raise SystemExit(main())
