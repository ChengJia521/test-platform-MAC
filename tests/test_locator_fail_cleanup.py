"""跑批收尾后，脚本目录里的 locator_fail_*.json 要随归因一起清掉。

它们只服务本次失败归因（已写进 failure_analysis.json），留着会一次攒上百个。
"""

import json
import os

from core.ui import run_report


def test_cleanup_removes_locator_fail_only(tmp_path):
    run_dir = str(tmp_path / "run")
    scripts = tmp_path / "run" / "scripts" / "ui"
    scripts.mkdir(parents=True)
    os.makedirs(run_dir, exist_ok=True)
    (scripts / "test_01.py").write_text("", encoding="utf-8")
    (scripts / "locator_fail_120801.json").write_text("{}", encoding="utf-8")
    (scripts / "locator_fail_120847.json").write_text("{}", encoding="utf-8")
    (scripts / "keep_me.json").write_text("{}", encoding="utf-8")
    # 早先版本把产物写在 run 目录本身，也要清
    (tmp_path / "run" / "locator_fail_080000.json").write_text("{}", encoding="utf-8")
    with open(os.path.join(run_dir, "result.json"), "w", encoding="utf-8") as f:
        json.dump({"script": str(scripts / "test_01.py")}, f)

    assert run_report._cleanup_locator_fail(run_dir) == 3
    left = sorted(os.listdir(scripts))
    assert left == ["keep_me.json", "test_01.py"]
