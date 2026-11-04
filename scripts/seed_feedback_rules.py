#!/usr/bin/env python3
"""把「通用测试用例反模式」写进【全局】知识库，让所有项目生成时强制规避。

设计（与 kb_store 两层架构对齐）：
  - 通用写作反模式 -> 全局 `_shared`（对所有项目成立，常驻生效）
  - 项目专属业务约束 -> 该项目 own 文件（通过 --project 指定）

平台 KB 已是「`_shared` 打底 + 项目 own 追加」的叠加语义（见 core/kb_store.py）。
本脚本只负责「把通用口径灌进 `_shared`」，不碰任何项目私有文件，因此：
  新项目即便 KB 全空，也能立刻吃到这 3 条全局口径 —— 直接解决冷启动。

5 类高频糊弄写法（显示正常/登录成功/缺前缀/P3或高低中/预期为空）合并为 3 条
完整口径规则，正好落在 lesson_inject 的规则注入上限(MAX_RULES=3)内，全部常驻。

用法：
    .venv/Scripts/python.exe scripts/seed_feedback_rules.py            # 灌全局 _shared
    .venv/Scripts/python.exe scripts/seed_feedback_rules.py --check    # 只看全局现有规则
    .venv/Scripts/python.exe scripts/seed_feedback_rules.py --project "某项目"  # 项目专属
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core import kb_store

# 全局通用口径：3 条，覆盖 5 类反模式。chapter="" 表示对所有章节生效。
GLOBAL_RULES = [
    ("预期可判定", "预期结果必须可判定：禁止出现「显示正常/正常/运行正常/响应正常/"
     "成功/正确/合理/无误/符合预期」等模糊词，且预期结果列不得为空；"
     "必须给出具体文案、数值、状态或跳转地址，使工程师照做能得到唯一 PASS/FAIL 结论"),
    ("标题与编号", "用例标题必须以【正向】/【异常】/【边界】之一开头、动词开头且≤40字；"
     "用例编号（UI-001/API-001）在同一模块内连续唯一、不跳号不重复"),
    ("优先级与对应", "优先级只能取 P0/P1/P2，禁止写 高/中/低 或 P3 等非法值；"
     "测试步骤与预期结果编号数量必须相等且逐条对应，不得步骤写3条、预期只写1条或错位"),
]


def _rule_entry(keyword: str, text: str) -> dict:
    import time
    return {
        "rule": text, "chapter": "", "keyword": keyword,
        "source": "seed", "source_count": 1,
        "updated": time.strftime("%Y-%m-%d"),
    }


def seed(target_project: str = "") -> list[str]:
    """把 GLOBAL_RULES 写入目标（空=全局 _shared）的 review_rules，去重后返回新增条数。"""
    rules = kb_store.load_own("review_rules", target_project) or []
    existing = {r.get("rule") for r in rules if isinstance(r, dict)}
    added = 0
    for kw, text in GLOBAL_RULES:
        if text in existing:
            continue
        rules.append(_rule_entry(kw, text))
        existing.add(text)
        added += 1
    if added:
        kb_store.save_kb("review_rules", target_project, rules)
    return added


def show_global() -> None:
    rules = kb_store.load_merged("review_rules", "")
    print(f"全局 _shared 现有 {len(rules)} 条口径规则：")
    for i, r in enumerate(rules, 1):
        tag = "【全局】" if not r.get("chapter") else f"【{r.get('chapter')}】"
        print(f"  {i}. {tag} {r.get('rule', '')[:60]}…")


def main() -> None:
    args = sys.argv[1:]
    if "--check" in args:
        show_global()
        return
    project = ""
    if "--project" in args:
        idx = args.index("--project")
        if idx + 1 < len(args):
            project = args[idx + 1]
    if project:
        n = seed(project)
        print(f"完成：{n} 条通用口径已写入项目「{project}」的 review_rules"
              f"（全局 _shared 仍对其生效，无需重复写入）。")
    else:
        n = seed("")
        print(f"完成：{n} 条通用口径已写入全局 _shared/review_rules.json"
              f"（对所有项目常驻生效，解决冷启动）。")
        show_global()


if __name__ == "__main__":
    main()
