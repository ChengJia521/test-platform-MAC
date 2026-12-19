#!/usr/bin/env python3
"""一键装配 Agent 开发环境：提交闸门 + 开发纪律 skill + AGENTS.md 自检。

为什么需要这个脚本：规矩写在仓库里不等于生效——
  * `core.hooksPath` 是**本地 git 配置**，clone 下来不会自动带上；
  * skill 要落到 Agent 自己的 skills 目录才会被加载；
  * 换机器 / 换 Agent 时这两步最容易漏，漏了就等于没有规矩。

用法：
    python3 scripts/setup_agent_env.py             # 主目录 ~/.dsh/skills，并软链到其它已存在客户端
    python3 scripts/setup_agent_env.py --dest X    # 只装到指定 skills 目录（不分发）
    python3 scripts/setup_agent_env.py --all       # 同步仓库 skills/ 下全部技能（默认只同步 3 个纪律技能）
    python3 scripts/setup_agent_env.py --check     # 只检查，不改任何东西（CI/新机自检）

幂等：主目录覆盖仓库里同名的 skill（仓库是唯一真源）；其它客户端只为仓库技能建软链，
不触碰客户端自己的独立技能（同名且非软链的已存在目录一律跳过）。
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

# 主目录：DSH 的 skills 目录（DSH_HOME 由运行时注入，默认 ~/.dsh）
DSH_SKILLS = Path(os.environ.get("DSH_HOME", Path.home() / ".dsh")) / "skills"
# 其它客户端 skills 目录：只对已存在的目录同步软链，不新建
CLIENT_SKILL_DIRS = [
    Path.home() / ".codex" / "skills",
    Path.home() / ".claude" / "skills",
    Path.home() / ".agents" / "skills",
    Path.home() / ".workbuddy" / "skills",
]


def detect_dest() -> Path:
    """主目录固定为 DSH 的 skills 目录。"""
    return DSH_SKILLS


def client_dests(primary: Path) -> list[Path]:
    """已存在且不是主目录的其它客户端 skills 目录。"""
    out = []
    for cand in CLIENT_SKILL_DIRS:
        try:
            if cand.resolve() == primary.resolve():
                continue
        except OSError:
            pass
        if cand.is_dir():
            out.append(cand)
    return out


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


def _same_tree(a: Path, b: Path) -> bool:
    """两棵目录内容完全一致（文件名与字节）。"""
    fa = sorted(p.relative_to(a).as_posix() for p in a.rglob("*") if p.is_file())
    fb = sorted(p.relative_to(b).as_posix() for p in b.rglob("*") if p.is_file())
    if fa != fb:
        return False
    return all((a / f).read_bytes() == (b / f).read_bytes() for f in fa)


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
        if target.is_symlink() and target.resolve() == src.resolve():
            print("  ✓ %-32s 已软链到仓库，跳过" % name)
            continue
        if target.is_dir() and _same_tree(src, target):
            print("  ✓ %-32s 已是最新（内容一致），跳过" % name)
            continue
        if target.is_symlink() or target.is_file():
            target.unlink()
        elif target.exists():
            shutil.rmtree(target)
        shutil.copytree(src, target)
        print("  ✓ %-32s -> %s" % (name, target))
    return ok


def link_skills(dest: Path, names: list[str], primary: Path) -> bool:
    """在其它客户端目录里为仓库技能建软链；已存在的非软链同名目录视为独立技能，跳过不覆盖。"""
    ok = True
    for name in names:
        src = primary / name
        if not (src / "SKILL.md").is_file():
            print("  ✗ 主目录缺 %s，无法软链到 %s" % (name, dest))
            ok = False
            continue
        target = dest / name
        if target.is_symlink():
            if target.resolve() == src.resolve():
                print("  ✓ %-32s 已软链 -> %s" % (name, target))
                continue
            target.unlink()
        elif target.exists():
            print("  - %-32s 已存在独立技能，跳过（不覆盖）" % name)
            continue
        try:
            target.symlink_to(src, target_is_directory=True)
            print("  ✓ %-32s 软链 -> %s" % (name, target))
        except OSError as e:
            print("  ✗ %-32s 软链失败：%s" % (name, e))
            ok = False
    return ok


def check(dest: Path, names: list[str], extra: list[Path] | None = None) -> bool:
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
    for d in extra or []:
        for name in names:
            target = d / name
            if target.is_symlink() or target.exists():
                print("  ✓ 客户端已就位：%s -> %s" % (name, target))
            else:
                print("  ✗ 客户端缺：%s（期望 %s）" % (name, target))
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

    # 显式 --dest 只装该目录；默认装主目录并软链到其它已存在客户端
    extras = [] if args.dest else client_dests(dest)
    print("仓库：%s" % ROOT)
    print("目标：%s" % dest)
    if args.check:
        ok = check(dest, names, extras)
        print("\n结果：%s" % ("全部就位" if ok else "有缺失，请不带 --check 跑一次装配"))
        return 0 if ok else 1

    print("\n[1/3] 提交闸门")
    ok_hook = setup_hooks()
    print("\n[2/3] 开发纪律 skill（%d 个）-> 主目录" % len(names))
    ok_skill = install_skills(dest, names)
    print("\n[3/3] 其它客户端软链")
    ok_link = True
    if extras:
        for d in extras:
            print("  -> %s" % d)
            ok_link = link_skills(d, names, dest) and ok_link
    else:
        print("  （无其它已存在客户端目录，跳过）")

    print("\n下一步：新开一个会话，让 Agent 重新扫描 skills 目录。")
    return 0 if (ok_hook and ok_skill and ok_link) else 1


if __name__ == "__main__":
    sys.exit(main())
