# -*- coding: utf-8 -*-
"""证据包守门：evidence/ 进仓库前必须脱敏、小巧、带 manifest。

跨机器核对只认报告不认数据，所以「报告里混进内网地址/密钥」等于把防线挪到仓库里。
"""
from __future__ import annotations

import json
import os

from scripts import collect_evidence as ce

MASKED = ["10.1.2.3", "192.168.5.9", "172.20.0.8", "127.0.0.1"]
MAX_BYTES = 256 * 1024


def test_scrub_masks_private_hosts():
    for ip in MASKED:
        assert ip not in ce.scrub(f"部署在 {ip} 上跑"), ip
        assert "<host>" in ce.scrub(f"部署在 {ip} 上跑")


def test_scrub_keeps_public_looking_version_numbers():
    """版本号/取值不能被当成 IP 抹掉，否则证据失真。"""
    s = "要求 v1.2.3 版本，阈值 3.14"
    assert ce.scrub(s) == s


def test_scrub_masks_secret_values():
    out = ce.scrub('"password": "pass123", token=abc123def')
    assert "pass123" not in out and "abc123def" not in out
    assert out.count("<redacted>") == 2


def test_scrub_replaces_repo_root_but_keeps_path_shape():
    """替换成 <repo> 而不是删掉——证据里的路径要还能看出是 data/kb 还是 core/。"""
    out = ce.scrub(os.path.join(ce.ROOT, "data", "kb", "x.json"))
    assert ce.ROOT not in out
    assert "<repo>" in out and "data" in out and "kb" in out


def test_scrub_leaves_business_text_alone():
    """只打账号/密码这类赋值形态，正常句子里的「账号」不动。"""
    s = "用例：账号为空时提示不能为空"
    assert ce.scrub(s) == s


def test_scrub_masks_home_dir_user_name():
    """仓库外的绝对路径（工具临时文件）带机器用户名 → 换成 <home>，路径形状保留。

    2026-11-05 实测漏过一处：基准台把 `C:\\Users\\<名>\\AppData\\...\\q.json`
    写进 quality.txt，只遮仓库根抓不到它。
    """
    win = r"C:\Users\somebody\AppData\Local\Temp\ev-x\q.json"
    out = ce.scrub(win)
    assert "somebody" not in out and out.startswith("<home>")
    assert out.endswith("q.json")
    for p in ("/Users/somebody/x.json", "/home/somebody/x.json"):
        assert "somebody" not in ce.scrub(p), p


def test_evidence_tree_is_publishable():
    """仓库里已有的每份证据：必须有 manifest，且不含敏感串、不超重。"""
    if not os.path.isdir(ce.EVID):
        return
    for name in os.listdir(ce.EVID):
        d = os.path.join(ce.EVID, name)
        if not os.path.isdir(d):
            continue
        assert os.path.exists(os.path.join(d, "manifest.json")), f"{name} 缺 manifest"
        for f in os.listdir(d):
            p = os.path.join(d, f)
            assert os.path.getsize(p) < MAX_BYTES, f"{name}/{f} 超过 256KB"
            text = open(p, encoding="utf-8", errors="replace").read()
            for ip in MASKED:
                assert ip not in text, f"{name}/{f} 含内网地址 {ip}"
            for word in ("password", "api_key", "apikey"):
                assert word not in text.lower() or "<redacted>" in text, \
                    f"{name}/{f} 含明文 {word}"
            for pat in ("C:\\Users\\", "/Users/", "/home/"):
                assert pat not in text, f"{name}/{f} 含家目录路径 {pat}"


def test_manifest_is_json_with_commit():
    if not os.path.isdir(ce.EVID):
        return
    for name in os.listdir(ce.EVID):
        p = os.path.join(ce.EVID, name, "manifest.json")
        if not os.path.exists(p):
            continue
        m = json.load(open(p, encoding="utf-8"))
        assert m["project"] and m["created"]
        assert "commit" in m["git"] and "files" in m
