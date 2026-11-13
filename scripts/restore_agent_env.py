#!/usr/bin/env python3
"""用口令还原仓库里的加密凭据包（`_sealed/agent-env.tar.gz.enc`）。

为什么是加密包而不是明文：密钥一旦进 Git 历史就删不干净，谁 clone 都能翻出来。
加密后入库，接手方只需要一个口令，不用再向任何人复制粘贴 key。

用法：
    python3 scripts/restore_agent_env.py            # 交互输入口令
    python3 scripts/restore_agent_env.py --list     # 只看包内有哪些文件，不解密落盘
    python3 scripts/restore_agent_env.py --force    # 已存在文件时直接覆盖（不询问）

依赖：openssl（macOS/Linux 自带；Windows 用 Git Bash 自带的 openssl）。
"""
from __future__ import annotations

import argparse
import getpass
import os
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEALED = ROOT / "_sealed" / "agent-env.tar.gz.enc"


def decrypt(passphrase: str) -> bytes:
    """openssl 解密到内存，口令走 stdin（不出现在进程参数里）。"""
    proc = subprocess.run(
        ["openssl", "enc", "-d", "-aes-256-cbc", "-pbkdf2", "-iter", "200000",
         "-in", str(SEALED), "-pass", "stdin"],
        input=(passphrase + "\n").encode(), capture_output=True)
    if proc.returncode != 0:
        raise SystemExit("解密失败（口令不对，或 openssl 不可用）：%s"
                         % proc.stderr.decode("utf-8", "replace").strip()[:200])
    return proc.stdout


def main() -> int:
    ap = argparse.ArgumentParser(description="还原加密凭据包")
    ap.add_argument("--list", action="store_true", help="只列出包内文件")
    ap.add_argument("--force", action="store_true", help="覆盖已存在文件不询问")
    args = ap.parse_args()

    if not SEALED.is_file():
        print("找不到 %s" % SEALED)
        return 1

    passphrase = (os.environ.get("AGENT_ENV_PASSPHRASE") or "").strip()
    if not passphrase:
        passphrase = getpass.getpass("凭据口令：").strip()
    if not passphrase:
        print("口令为空")
        return 1

    data = decrypt(passphrase)
    with tempfile.TemporaryDirectory() as tmp:
        tar_path = Path(tmp) / "env.tar.gz"
        tar_path.write_bytes(data)
        with tarfile.open(tar_path, "r:gz") as tf:
            names = tf.getnames()
            if args.list:
                print("包内文件（共 %d 个）：" % len(names))
                for n in names:
                    exists = (ROOT / n).is_file()
                    print("  %s %s" % ("[已存在]" if exists else "[新增]  ", n))
                return 0

            conflicts = [n for n in names if (ROOT / n).exists()]
            if conflicts and not args.force:
                print("以下文件已存在，继续会覆盖：")
                for n in conflicts:
                    print("  " + n)
                if input("继续？[y/N] ").strip().lower() not in ("y", "yes"):
                    print("已取消")
                    return 1
            tf.extractall(ROOT)

    print("已还原 %d 个文件到仓库根：" % len(names))
    for n in names:
        print("  " + n)
    print("\n注意：这些文件都在 .gitignore 里，不会被再次提交。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
