# -*- coding: utf-8 -*-
"""3A-R1 只读基线验证器（第一阶段）。

两个入口：
  1) pytest（默认）：只验证样本完整性 + 证据采集/差异比较器本身，含真阳性与反例；
     业务结论**不算通过**，也不写业务断言。
  2) 显式命令行 `python tests/test_threshold_coverage_baseline.py --business`：
     跑全量业务对比，逐项输出 一致/偏差/不可观测/执行受阻，发现业务偏差返回非零，
     但继续收齐所有样本。

严禁：xfail、跳过、吞异常、复制生产算法当判官、把当前错误结果锁为正确。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
FIXTURE = ROOT / "tests" / "fixtures" / "threshold_coverage_v1.json"
VERDICTS = {"C", "M", "X", "U", "P"}
GROUP_SIZES = {"A": 18, "B": 22, "C": 10, "D": 16, "E": 12, "F": 14, "G": 10, "H": 10}


def load_fixture():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def expected_ids():
    return [f"{g}{i:02d}" for g, n in GROUP_SIZES.items() for i in range(1, n + 1)]


# ---------- 样本完整性（pytest 默认验证对象） ----------

def test_fixture_sha256_matches_spec_record():
    """附件哈希须与规格 §5 记录一致（规格在隔离目录 manifest 记录）。"""
    digest = hashlib.sha256(FIXTURE.read_bytes()).hexdigest()
    # 冻结时的值；冻结后只读，变化即视为样本被篡改。
    assert digest == "476eb4d04717e019c09f23eed068d7278fc28fa9c6afff396a071122f4b5d639", digest


def test_sample_count_and_unique_ids():
    fx = load_fixture()
    ids = [s["id"] for s in fx["samples"]]
    assert len(ids) == 112, len(ids)
    assert len(set(ids)) == 112
    assert ids == expected_ids()


def test_group_distribution():
    fx = load_fixture()
    counts = {}
    for s in fx["samples"]:
        g = s["group"]
        counts[g] = counts.get(g, 0) + 1
    assert counts == GROUP_SIZES, counts


def test_each_sample_reconstructable_and_assertable():
    fx = load_fixture()
    for s in fx["samples"]:
        assert s.get("scenario"), s["id"]
        ec = s.get("input", {}).get("existing_case", {})
        for k in ("用例标题", "前置条件", "测试步骤", "预期结果"):
            assert ec.get(k), (s["id"], k)
        req = s.get("requirement", {})
        assert req.get("source") and req.get("text"), s["id"]
        asserts = s.get("assertions", [])
        assert asserts, s["id"]
        for a in asserts:
            assert a["verdict"] in VERDICTS, (s["id"], a)
            assert a["point"] and a["action"] and a["reason"], (s["id"], a)


def test_target_points_match_assertions():
    """target.points 与子断言 point 一一对应（内部一致性，反例：少挂一个点）。"""
    fx = load_fixture()
    for s in fx["samples"]:
        points = [a["point"] for a in s["assertions"]]
        assert s["target"]["points"] == points, (s["id"], s["target"]["points"], points)


def test_known_conclusions_anchored():
    """关键样本结论锚定；改错任一已知真值应被检出。"""
    anchored = {
        "A01": [("100", "C")], "A12": [("101", "X")], "A09": [("101", "C")],
        "B03": [("4", "C")], "B08": [("4", "X")], "B05": [("空", "C"), ("4", "M")],
        "C10": [("4", "C"), ("4", "X")], "D02": [("169", "C")],
        "E03": [("0", "C")], "G01": [("100", "C"), ("101", "P")],
    }
    byid = {s["id"]: s for s in load_fixture()["samples"]}
    for sid, pairs in anchored.items():
        got = [(a["point"], a["verdict"]) for a in byid[sid]["assertions"]]
        assert got == pairs, (sid, got, pairs)


# ---------- 差异比较器本身（含真阳性/反例） ----------

def classify(expected, observed, observable=True):
    """纯函数：期望判定 vs 可观测的生产输出 → 差异类别。

    observable=False 时，生产接口答不出该点，只能记「不可观测」，不反推。
    """
    if not observable:
        return "不可观测"
    if expected == observed:
        return "一致"
    return "偏差"


def test_comparator_true_positive():
    assert classify("C", "C") == "一致"
    assert classify("X", "X") == "一致"


def test_comparator_negative_cases():
    assert classify("C", "M") == "偏差"
    assert classify("M", "C") == "偏差"
    assert classify("U", "不可观测", observable=False) == "不可观测"
    assert classify("C", "臆测值", observable=False) == "不可观测"


# ---------- 业务对比（显式入口） ----------

def _prod():
    sys.path.insert(0, str(ROOT))
    from core.generator import thresholds as th  # noqa: WPS433
    return th


def _blob(sample):
    c = sample["input"]["existing_case"]
    return "\n".join(str(c.get(k) or "") for k in ("用例标题", "前置条件", "测试步骤", "预期结果"))


def _observable_points(sample):
    """返回 (可观测点集合, 生产计数命中值, 备注)。只报告接口能回答的部分。"""
    th = _prod()
    blob = _blob(sample)
    hits = set()
    items = th.extract(sample["requirement"]["text"])
    for it in items:
        hits |= th.count_hit(it, blob)
    return hits, sorted(hits), [(i["kind"], i.get("value"), i.get("lo"), i.get("hi"), i["unit"]) for i in items]


# 生产接口只能回答「取值是否同现」；方向(X/C)、策略(U/P)、留空(空)、
# 格式、语义点、非抽取单位（分钟/小时当数字不在 blob 的带单位文本里）均不可反推。
_UNOBSERVABLE_LITERAL = {"空", "格式", "数值边界", "分段", "换算", "限制", "提交结果",
                         "未知", "删除证明", "待澄清", "顺序无关", "通用性", "不重复",
                         "不吞候选", "合并", "分别判定", "两规则", "本模块", "另一模块",
                         "触发路径", "覆盖", "容错", "一致性", "规则身份", "候选数",
                         "过滤数", "实增数", "最终覆盖", "新增内容", "新增结论", "当次核对",
                         "ZIP完整", "工作簿可打开", "目标行内容", "绑定语义", "删除证明"}
_UNOBSERVABLE_RULE = {"轨迹范围", "跨度", "5分钟", "输入1", "选择1"}


def _business_rows():
    """用当前生产代码算可观测事实，与冻结真值逐点对照（规格 §1.13）。

    生产接口只能回答「取值是否同现」，答不出方向/归属/策略 → 记「不可观测」，
    不反推它能区分 M/X/U。期望 C 却连取值都未命中 → 可观测「偏差」。
    期望 C 且命中 → 命中维度「一致」（方向仍待人工真值）。
    """
    fx = load_fixture()
    rows = []
    for s in fx["samples"]:
        hits, hit_list, items = _observable_points(s)
        for a in s["assertions"]:
            pt = str(a["point"])
            verdict = a["verdict"]
            semantic = (pt in _UNOBSERVABLE_LITERAL or pt in _UNOBSERVABLE_RULE
                        or not pt.isdigit())
            # hits 内是 int，point 来自 JSON 断言是 str，须统一类型再比，
            # 否则 "100" in {100} 恒 False，制造假阳性偏差。
            hit = pt.isdigit() and int(pt) in hits
            if verdict == "C" and not semantic:
                category = "一致" if hit else "偏差"
                observed = "命中" if hit else "未命中"
                note = ("命中维度可比；方向/预期由人工真值冻结" if hit else
                        "生产 extract/count_hit 未命中该取值，无法支撑正确覆盖")
            else:
                category = "不可观测"
                observed = ("命中" if hit else "未命中") if not semantic else "接口不可反推"
                note = ("期望为处置判定(%s)，生产接口不能反推方向/策略/归属" % verdict) \
                    if semantic else \
                    ("命中/未命中为事实，但期望%s不能单凭命中断言对错" % verdict)
            rows.append({
                "id": s["id"], "group": s["group"], "point": pt,
                "expected": verdict, "observed": observed,
                "category": category,
                "evidence": {
                    "input": s["scenario"], "extract": items, "hits": hit_list,
                    "note": note,
                },
            })
    return rows


def _business_main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("--business", action="store_true")
    ap.add_argument("--out", default="")
    args = ap.parse_args(argv)
    rows = _business_rows()
    n_cat = {}
    for r in rows:
        c = r["category"]
        n_cat[c] = n_cat.get(c, 0) + 1
    payload = {
        "mode": "business_compare",
        "note": "生产接口三处盲区：仅回答取值同现；方向/策略/留空/语义不可反推；命中≠正确。按规格记为不可观测，不伪装通过。",
        "assertions": len(rows),
        "categories": n_cat,
        "rows": rows,
    }
    out = Path(args.out) if args.out else None
    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"assertions": len(rows), "categories": n_cat}, ensure_ascii=False))
    for r in rows:
        if r["category"] == "偏差":
            print("偏差", r["id"], r["point"], "期望", r["expected"], "实测", r["observed"])
    return 1 if n_cat.get("偏差", 0) else 0


if __name__ == "__main__":
    raise SystemExit(_business_main(sys.argv[1:]))
