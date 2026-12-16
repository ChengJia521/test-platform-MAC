"""交付 xlsx ↔ rounds.file ↔ 契约指纹一一对应的机器校验。"""

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import enum_ab_delivery as dd  # noqa: E402

def _fp(frozen):
    from scripts.enum_ab_supplement import contract_fingerprint
    return contract_fingerprint(frozen)


def _book(path, rows):
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.append(["用例标题", "备注"])
    for i in range(rows):
        ws.append([f"c{i}", "TP-01"])
    wb.save(path)


def _rounds(tmp_path, n1=2, n2=3):
    tmp_path.mkdir(parents=True, exist_ok=True)
    p1, p2 = tmp_path / "r1.xlsx", tmp_path / "r2.xlsx"
    _book(p1, n1)
    _book(p2, n2)
    return ([{"name": "r1", "file": str(p1), "cases": n1},
             {"name": "r2", "file": str(p2), "cases": n2}],
            [{"id": "TP-01", "dim": "rule", "rule_ids": ["R1"]}])


def test_stamp_and_check_pass(tmp_path):
    rounds, frozen = _rounds(tmp_path)
    fp = _fp(frozen)
    dd.stamp_delivery(rounds, fp)
    assert dd.archive_delivery_check(rounds, frozen, fp, str(tmp_path)) is True
    assert rounds[0]["contract_fingerprint"] == fp
    assert len(rounds[0]["file_sha256"]) == 64


def test_duplicate_file_or_tamper_or_wrong_fp_fail(tmp_path):
    rounds, frozen = _rounds(tmp_path)
    fp = _fp(frozen)
    dd.stamp_delivery(rounds, fp)
    dup = [dict(rounds[0]), dict(rounds[0])]
    assert dd.archive_delivery_check(dup, frozen, fp, str(tmp_path)) is False
    with open(rounds[1]["file"], "ab") as f:
        f.write(b"tamper")
    assert dd.archive_delivery_check(rounds, frozen, fp, str(tmp_path)) is False
    rounds2, frozen2 = _rounds(tmp_path / "fresh")
    dd.stamp_delivery(rounds2, fp)
    assert dd.archive_delivery_check(rounds2, frozen2, "b" * 64, str(tmp_path / "fresh")) is False
    assert dd.archive_delivery_check(rounds2, frozen2, fp,
                                     str(tmp_path / "outside")) is False


def test_fp_must_match_frozen_contract(tmp_path):
    from scripts.enum_ab_supplement import contract_fingerprint
    rounds, frozen = _rounds(tmp_path)
    fp = contract_fingerprint(frozen)
    dd.stamp_delivery(rounds, fp)
    assert dd.archive_delivery_check(rounds, frozen, fp, str(tmp_path)) is True
    assert dd.archive_delivery_check(rounds, frozen, "c" * 64, str(tmp_path)) is False
