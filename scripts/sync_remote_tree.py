#!/usr/bin/env python3
"""把本地 HEAD 的完整文件树同步到远端分支（覆盖式，不是增量）。

为什么需要这个脚本：直推 GitHub 会 non-fast-forward（远端历史早前经 API 重建过，
SHA 与本地不同）；而「按单提交增量重建 tree」的老写法有致命缺陷——base_tree 取远端
parent，一旦远端 parent 缺过更早的提交，那些改动就**永远补不上**，但每次都打印推送成功。
实测就这样漏了 18 处文件（core/ui/locator_*、assertion_*、.gitignore、一份 md 清单），
而 `git status` 和提交历史都看不出来。

所以这里统一按**完整树**同步：比对本地 HEAD tree 与远端 tree，算出新增/改动/删除一次推平。

两个必须知道的坑：
1. tree 里引用远端不存在的 blob → 422 Unprocessable Entity。必须先 `POST /git/blobs`
   拿到远端 blob sha（二进制文件同样走 base64）。
2. Windows `autocrlf` 下不能用 `read_bytes()` 读工作区文件：工作区是 CRLF、git 对象是 LF，
   传上去 blob sha 与 HEAD 对不上（实测 12 个文件假失败）。必须 `git cat-file blob <sha>`。

用法：
    python3 scripts/sync_remote_tree.py <branch> <message>
    python3 scripts/sync_remote_tree.py <branch> <message> --dry-run            # 只打印差异
    python3 scripts/sync_remote_tree.py <branch> <message> --keep-remote-only  # 保留远端独有文件

`--keep-remote-only` 用在 main / mac-dev 这类「远端有本地没有的文件」的分支
（如 bugs/ 缺陷单与截图证据），不加会把它们删掉。

凭据：从 `git remote get-url origin` 里的 `x-access-token:<TOKEN>@github.com/...` 提取，
不硬编码。取不到就说明该 remote 没配 token，改用带凭据的 origin 或先在本地配置。

推完务必核验（脚本只保证「按本地算出的差异已提交」，不保证远端真的改对了）：
    python3 -c "…比对 tree…"   # 或见 HANDOFF.md §7 的核验片段
"""
from __future__ import annotations

import base64
import json
import subprocess
import sys
import urllib.request
from pathlib import Path

OWNER, REPO = "ChengJia521", "test-platform-MAC"
API = "https://api.github.com"
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
TOKEN = ""


def sh(*args: str) -> str:
    return subprocess.run(args, capture_output=True, text=True, check=True).stdout


def call(method: str, path: str, body: dict | None = None) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        API + path, data=data, method=method,
        headers={"Authorization": "Bearer " + TOKEN,
                 "Accept": "application/vnd.github+json",
                 "Content-Type": "application/json"})
    with OPENER.open(req, timeout=120) as r:
        raw = r.read().decode()
        return json.loads(raw) if raw.strip() else {}


def local_tree() -> dict[str, tuple[str, str]]:
    """path -> (mode, blob sha)，保留可执行位；关闭中文路径转义。"""
    out = sh("git", "-c", "core.quotepath=false", "ls-tree", "-r", "HEAD")
    res: dict[str, tuple[str, str]] = {}
    for line in out.splitlines():
        meta, path = line.split("\t", 1)
        mode, typ, sha = meta.split()
        if typ == "blob":
            res[path] = (mode, sha)
    return res


def remote_tree(sha: str) -> dict[str, tuple[str, str]]:
    t = call("GET", f"/repos/{OWNER}/{REPO}/git/trees/{sha}?recursive=1")
    res: dict[str, tuple[str, str]] = {}
    for e in t["tree"]:
        if e["type"] == "blob":
            res[e["path"]] = (e["mode"], e["sha"])
    return res


def main() -> int:
    global TOKEN
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    keep = "--keep-remote-only" in sys.argv
    dry = "--dry-run" in sys.argv
    if len(args) < 2:
        print("用法：sync_remote_tree.py <branch> <message> "
              "[--dry-run] [--keep-remote-only]")
        return 2
    branch, message = args[0], args[1]
    try:
        TOKEN = sh("git", "remote", "get-url", "origin").split(
            "x-access-token:", 1)[1].split("@", 1)[0].strip()
    except (IndexError, subprocess.CalledProcessError):
        print("取不到 token：origin 未配成 https://x-access-token:<TOKEN>@github.com/...")
        return 1

    ref = call("GET", f"/repos/{OWNER}/{REPO}/git/ref/heads/{branch}")
    parent = ref["object"]["sha"]
    base = call("GET", f"/repos/{OWNER}/{REPO}/git/commits/{parent}")["tree"]["sha"]
    print("远端 %s tip=%s tree=%s" % (branch, parent[:8], base[:8]))

    loc, rem = local_tree(), remote_tree(parent)
    add = [p for p in loc if p not in rem]
    mod = [p for p in loc if p in rem and loc[p] != rem[p]]
    keep_only = [p for p in rem if p not in loc] if keep else []
    dele = [] if keep else [p for p in rem if p not in loc]
    print("新增 %d / 改动 %d / 删除 %d%s" % (
        len(add), len(mod), len(dele),
        "（保留远端独有 %d）" % len(keep_only) if keep else ""))
    for p in add + mod:
        print("  + %s" % p)
    for p in dele:
        print("  - %s" % p)
    for p in keep_only:
        print("  = %s（保留远端独有）" % p)

    if dry:
        print("（dry-run，未推送）")
        return 0
    if not (add or mod or dele):
        print("远端已与本地一致，无需推送")
        return 0

    entries = []
    for p in add + mod:
        raw = subprocess.run(["git", "cat-file", "blob", loc[p][1]],
                             capture_output=True, check=True).stdout
        blob = call("POST", f"/repos/{OWNER}/{REPO}/git/blobs",
                    {"content": base64.b64encode(raw).decode(), "encoding": "base64"})
        entries.append({"path": p, "mode": loc[p][0], "type": "blob", "sha": blob["sha"]})
    entries += [{"path": p, "mode": rem[p][0], "type": "blob", "sha": None}
                for p in dele]
    print("上传 blob %d 个，删除 %d 个" % (len(add) + len(mod), len(dele)))

    tree = call("POST", f"/repos/{OWNER}/{REPO}/git/trees",
                {"base_tree": base, "tree": entries})["sha"]
    author = sh("git", "log", "-1", "--format=%an <%ae>", "HEAD").strip()
    when = sh("git", "log", "-1", "--format=%aI", "HEAD").strip()
    commit = call("POST", f"/repos/{OWNER}/{REPO}/git/commits",
                  {"message": message, "tree": tree, "parents": [parent],
                   "author": {"name": author.split("<")[0].strip(),
                              "email": author.split("<")[1].split(">")[0].strip(),
                              "date": when}})
    call("PATCH", f"/repos/{OWNER}/{REPO}/git/refs/heads/{branch}",
         {"sha": commit["sha"], "force": False})
    print("已推送：%s → %s" % (parent[:8], commit["sha"][:8]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
