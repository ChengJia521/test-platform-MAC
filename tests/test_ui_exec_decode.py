"""执行链路的两个「崩溃点」回归：pytest 输出解码、env 里的 None。

历史故障：中文 Windows 上 pytest 按 GBK 往管道写，父进程（subprocess text=True）
按 UTF-8 解 → 读线程抛 UnicodeDecodeError 直接死掉 → proc.stdout 变成 None →
`proc.stdout + proc.stderr` 报「unsupported operand type(s): NoneType + str」，
一整轮跑完（98 条用例、4 分钟）却被记成「启动失败」。
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from web.app2 import _decode_out, _pytest_env  # noqa: E402


def test_decode_gbk_chinese(real_projects):
    """GBK 中文不能变成乱码，也不能抛。"""
    assert _decode_out("商用大数据 通过".encode("gbk"), None) == "商用大数据 通过"


def test_decode_utf8_chinese(real_projects):
    assert _decode_out("商用大数据 通过".encode("utf-8"), b"") == "商用大数据 通过"


def test_decode_bad_bytes_falls_back():
    """两种编码都解不了时用 replace，绝不抛异常。"""
    got = _decode_out(b"\xb4\xff\xfe", b"")
    assert isinstance(got, str) and got


def test_decode_none_is_empty():
    """stdout/stderr 为 None（旧代码就是在这里 + 崩的）时返回空串。"""
    assert _decode_out(None, None) == ""
    assert _decode_out(None, b"tail") == "tail"


def test_env_none_sanitised_before_spawn():
    """_pytest_env 里 None 必须被换成空串才会进 subprocess 的 env。

    起进程的全链路验证见 scripts/verify_ui_exec.py 与
    scripts/selftest_ui_progress.py（真跑 pytest）。
    """
    clean = _pytest_env({"BASE_URL": None, "TEST_USER": "", "NUM": 5,
                         "BROWSER": "chromium"})
    assert clean["BASE_URL"] == ""
    assert clean["TEST_USER"] == ""
    assert clean["NUM"] == "5"
    assert clean["BROWSER"] == "chromium"
    assert all(isinstance(v, str) for v in clean.values())


def test_env_inherits_os_environ(monkeypatch):
    # 显式注入探针变量：依赖「父进程恰好有 PATH」会让这条在干净环境里红/绿不定，
    # 判定标准改成「父进程显式设的变量必须出现在子环境里」（2026-12-14 返工 4）。
    monkeypatch.setenv("DETERMINISM_PROBE", "1")
    """子进程必须继承 os.environ。

    只传表单字段时子进程拿不到 SystemRoot/PATH/TEMP，Windows 上连
    `import asyncio` 都会 OSError WinError 10106，pytest 收集阶段整轮死掉。
    """
    clean = _pytest_env({"BASE_URL": "http://x"})
    assert clean.get("DETERMINISM_PROBE") == "1"
    assert any(k.upper() == "PATH" or k.upper() == "SYSTEMROOT" for k in clean)
    assert clean["BASE_URL"] == "http://x"
    assert clean.get("PYTHONIOENCODING", "").lower().replace("-", "") == "utf8"
