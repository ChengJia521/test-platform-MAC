#!/usr/bin/env python3
"""一键装配 Agent 开发环境：提交闸门 + 开发纪律 skill + AGENTS.md 自检。

为什么需要这个脚本：规矩写在仓库里不等于生效——
  * `core.hooksPath` 是**本地 git 配置**，clone 下来不会自动带上；
  * skill 要落到 Agent 自己的 skills 目录才会被加载；
  * 换机器 / 换 Agent 时这两步最容易漏，漏了就等于没有规矩。

用法：
    python3 scripts/setup_agent_env.py             # 装到自动探测的目录
    python3 scripts/setup_agent_env.py --dest X    # 指定 skills 目录
    python3 scripts/setup_agent_env.py --check     # 只检查，不改任何东西（CI/新机自检）

幂等：重复执行会覆盖仓库里同名的 skill（仓库是唯一真源）。
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# 仓库 skills/ 里必须同步到 Agent 的「开发纪律」技能（其余项目技能按需 --all）
DISCIPLINE = [
    "systematic-debugging",
    "verification-before-completion",
    "writing-plans",
]

# AGENTS.md 必须包含的小节（缺任何一节 = 规矩没同步过来）
REQUIRED_SECTIONS = ["目标守恒", "常驻开发纪律", "提交闸门", "提交纪律"]

# DSH 自己的 skills 目录优先（DSH_HOME 由运行时注入）；其余是兼容其他 Agent 的旧候选
DSH_SKILLS = Path(os.environ.get("DSH_HOME", Path.home() / ".dsh")) / "skills"
DEST_CANDIDATES = [
    DSH_SKILLS,
    Path.home() / ".workbuddy" / "skills",
    Path.home() / ".claude" / "skills",
    Path.home() / ".codex" / "skills",
]


def detect_dest() -> Path:
    """优先用已存在的 Agent skills 目录；都没有则返回 DSH 的（待创建）。"""
    for cand in DEST_CANDIDATES:
        if cand.is_dir():
            return cand
    return DEST_CANDIDATES[0]


def git(*args: str) -> tuple[int, str]:
    p = subprocess.run(["git", "-C", str(ROOT)] + list(args),
                       capture_output=True, text=True)
    return p.returncode, (p.stdout + p.stderr).strip()


def setup_hooks() -> bool:
    code, out = git("config", "core.hooksPath", ".githooks")
    if code:
        print("  ✗ 设置 core.hooksPath 失败：%s" % out)
        return False
    hook = ROOT / ".githooks" / "commit-msg"
    if not hook.is_file():
        print("  ✗ 缺少 .githooks/commit-msg")
        return False
    print("  ✓ 提交闸门已启用（core.hooksPath=.githooks）")
    return True


def install_skills(dest: Path, names: list[str]) -> bool:
    ok = True
    dest.mkdir(parents=True, exist_ok=True)
    for name in names:
        src = ROOT / "skills" / name
        if not (src / "SKILL.md").is_file():
            print("  ✗ 仓库缺 skills/%s/SKILL.md" % name)
            ok = False
            continue
        target = dest / name
        if target.exists():
            shutil.rmtree(target)
        shutil.copytree(src, target)
        print("  ✓ %-32s -> %s" % (name, target))
    return ok


def check(dest: Path, names: list[str]) -> bool:
    ok = True
    code, out = git("config", "core.hooksPath")
    if out.strip() != ".githooks":
        print("  ✗ core.hooksPath = %r（应为 .githooks）" % out.strip())
        ok = False
    else:
        print("  ✓ core.hooksPath=.githooks")

    agents = ROOT / "AGENTS.md"
    text = agents.read_text(encoding="utf-8") if agents.is_file() else ""
    for sec in REQUIRED_SECTIONS:
        if sec in text:
            print("  ✓ AGENTS.md 含「%s」" % sec)
        else:
            print("  ✗ AGENTS.md 缺少「%s」小节" % sec)
            ok = False

    for name in names:
        target = dest / name / "SKILL.md"
        if target.is_file():
            print("  ✓ skill 已就位：%s" % name)
        else:
            print("  ✗ skill 未安装：%s（期望 %s）" % (name, target))
            ok = False
    return ok


def main() -> int:
    ap = argparse.ArgumentParser(description="装配 Agent 开发环境")
    ap.add_argument("--dest", help="Agent skills 目录（默认自动探测）")
    ap.add_argument("--all", action="store_true", help="同步仓库 skills/ 下全部技能")
    ap.add_argument("--check", action="store_true", help="只检查不修改")
    args = ap.parse_args()

    names = DISCIPLINE
    if args.all:
        names = sorted(p.name for p in (ROOT / "skills").iterdir() if p.is_dir())
    dest = Path(args.dest).expanduser() if args.dest else detect_dest()

    print("仓库：%s" % ROOT)
    print("目标：%s" % dest)
    if args.check:
        ok = check(dest, names)
        print("\n结果：%s" % ("全部就位" if ok else "有缺失，请不带 --check 跑一次装配"))
        return 0 if ok else 1

    print("\n[1/2] 提交闸门")
    ok_hook = setup_hooks()
    print("\n[2/2] 开发纪律 skill（%d 个）" % len(names))
    ok_skill = install_skills(dest, names)

    print("\n下一步：新开一个会话，让 Agent 重新扫描 skills 目录。")
    return 0 if (ok_hook and ok_skill) else 1


if __name__ == "__main__":
    sys.exit(main())
