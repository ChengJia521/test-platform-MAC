"""契约漂移维自动发现归档契约：唯一最新、漂移、歧义 SKIP、显式目录。"""

import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import ci_gate_drift as dd  # noqa: E402


def _fp(points):
    import hashlib
    ids = sorted(str(p["id"]) for p in points if p.get("id"))
    return hashlib.sha256("\n".join(ids).encode("utf-8")).hexdigest()


def _setup(tmp_path, archive="enum_ab_v1", points=None, live=None,
           recorded=None, mtime=None):
    points = points or [{"id": "TP-01", "dim": "rule", "rule_ids": ["R1"]}]
    d = tmp_path / "data" / "eval" / "x" / archive
    d.mkdir(parents=True)
    (d / "points_frozen.json").write_text(
        json.dumps(points, ensure_ascii=False), encoding="utf-8")
    (d / "summary.json").write_text(json.dumps({
        "project": "P", "contract_fingerprint": recorded or _fp(points)
    }), encoding="utf-8")
    if mtime is not None:
        os.utime(d / "summary.json", (mtime, mtime))
    state = tmp_path / "data" / "projects" / "P" / "review"
    state.mkdir(parents=True, exist_ok=True)
    (state / "testpoints.json").write_text(json.dumps(
        {"frozen": {"points": live if live is not None else points}},
        ensure_ascii=False), encoding="utf-8")
    return d


def test_discovers_latest_archive_and_matches_live_frozen(tmp_path):
    _setup(tmp_path, "enum_ab_old", mtime=100)
    d = _setup(tmp_path, "enum_ab_new", mtime=200)
    cfg = {"contract_current": "", "_root": str(tmp_path), "max_drift": 0}
    got = dd.collect(cfg)
    assert got["status"] == "same"
    assert got["apis"] == [] and got["archive"] == d.name
    assert dd.dim(got, cfg)["ok"] is True
    assert dd.dim(got, cfg).get("skip") is not True
    assert dd.collect({"contract_current": str(d), "_root": str(tmp_path)})["status"] == "same"


def test_reports_drift_when_live_frozen_loses_a_point(tmp_path):
    _setup(tmp_path, "enum_ab_new", mtime=200,
           live=[{"id": "TP-02", "dim": "rule", "rule_ids": ["R2"]}])
    cfg = {"contract_current": "", "_root": str(tmp_path), "max_drift": 0}
    got = dd.collect(cfg)
    assert got["status"] == "drift"
    assert {x["id"] for x in got["apis"]} == {"TP-01", "TP-02"}
    assert dd.dim(got, cfg)["ok"] is False


def test_fingerprint_mismatch_is_drift(tmp_path):
    _setup(tmp_path, "enum_ab_new", recorded="deadbeef", mtime=200)
    got = dd.collect({"contract_current": "", "_root": str(tmp_path)})
    assert got["status"] == "drift"
    assert got["apis"] == [{"id": "contract_fingerprint"}]


def test_ambiguous_latest_archives_stay_skip_with_reason(tmp_path):
    _setup(tmp_path, "enum_ab_a", mtime=200)
    _setup(tmp_path, "enum_ab_b", mtime=200)
    got = dd.collect({"contract_current": "", "_root": str(tmp_path)})
    assert got["skip"] is True
    assert "多归档并存" in got["note"] and "解除" in got["note"]
    dim = dd.dim(got, {"max_drift": 0})
    assert dim["skip"] is True and dim["ok"] is True


def test_no_archive_stays_skip(tmp_path):
    got = dd.collect({"contract_current": "", "_root": str(tmp_path)})
    assert got["skip"] is True and "未发现" in got["note"]
