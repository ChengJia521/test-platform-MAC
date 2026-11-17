"""同一天、同项目、同类型的自动命名用例文件只保留一份（覆盖写）。

以前撞名就加 -2、-3……，一小时能堆出上百份内容近乎相同的 xlsx。
"""

import os

from core import store


def _src(d, payload=b"x"):
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, "src.xlsx")
    with open(p, "wb") as f:
        f.write(payload)
    return p


def test_same_day_save_overwrites_instead_of_piling_up(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", str(tmp_path / "projects"))
    src = _src(tmp_path / "src")

    first = store.save_case_file("演示项目", src, "ui")
    second = store.save_case_file("演示项目", src, "ui")

    assert first["file"] == second["file"]
    assert os.listdir(os.path.dirname(first["file"])) == [first["name"]]
