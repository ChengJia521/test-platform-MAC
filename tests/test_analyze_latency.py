"""耗时归因指标（scripts/analyze_latency）。

这脚本的产出会被用来做「压输出还是换模型」的决策，所以每个指标都要有
可判定的口径：分桶边界、相关性、会话切分、老数据排除，逐条钉住。
"""

from __future__ import annotations

import json

import pytest

from scripts import analyze_latency as al


def _row(elapsed=0.0, comp=1000, prompt=2000, msgs=3, source="agent",
         ts="2026-11-01 10:00:00"):
    return {"ts": ts, "model": "m", "elapsed": elapsed, "completion_tokens": comp,
            "prompt_tokens": prompt, "msgs": msgs, "source": source}


# ---------------------------------------------------------------- 分位数与相关
def test_pct_interpolates():
    assert al._pct([1, 2, 3, 4, 5], 0.5) == 3
    assert al._pct([10], 0.9) == 10
    assert al._pct([], 0.5) == 0
    # 90 分位落在第 4、5 个之间
    assert 4.5 < al._pct([1, 2, 3, 4, 5, 6], 0.9) <= 6


def test_pearson_sign():
    assert al._pearson([1, 2, 3, 4], [2, 4, 6, 8]) == pytest.approx(1.0)
    assert al._pearson([1, 2, 3, 4], [8, 6, 4, 2]) == pytest.approx(-1.0)
    assert abs(al._pearson([1, 2, 3], [5, 5, 5])) == 0        # 方差 0 不下结论
    assert al._pearson([1], [2]) == 0                          # 样本不足


# ---------------------------------------------------------------- 数据筛选
def test_untimed_rows_are_excluded():
    """老数据没有 elapsed，混进来会把均值拉到 0——必须单独计数、不参与统计。"""
    rows = [{"completion_tokens": 5000, "prompt_tokens": 9000},   # 老格式
            _row(elapsed=20.0)]
    m = al.analyze(rows)
    assert m["total"] == 2 and m["timed"] == 1 and m["untimed"] == 1
    assert m["elapsed"]["mean"] == 20.0


def test_buckets_cover_all_timed_rows():
    rows = [_row(elapsed=t) for t in (5, 20, 45, 90, 150, 200)]
    m = al.analyze(rows)
    assert sum(n for _, n, _ in m["buckets"]) == 6
    assert ("120~190s", 1, pytest.approx(16.7)) == m["buckets"][4]
    assert ("≥190s", 1, pytest.approx(16.7)) == m["buckets"][5]


def test_window_ratio_counts_at_or_over():
    rows = [_row(elapsed=t) for t in (100, 190, 200)]
    m = al.analyze(rows, window=190)
    assert m["over_window"]["count"] == 2          # 等于窗口也算撞上
    assert m["over_window"]["ratio"] == pytest.approx(66.7)


# ---------------------------------------------------------------- 会话切分
def test_sessions_split_on_gap():
    rows = [_row(ts="2026-11-01 10:00:00"), _row(ts="2026-11-01 10:00:30"),
            _row(ts="2026-11-01 10:05:00")]      # 第三条第 4.5 分钟 → 新会话
    assert [len(g) for g in al.sessions(rows)] == [2, 1]


def test_bad_timestamp_starts_new_session():
    rows = [_row(ts="2026-11-01 10:00:00"), _row(ts="坏时间")]
    assert [len(g) for g in al.sessions(rows)] == [1, 1]


# ---------------------------------------------------------------- 吞吐与结论
def test_throughput_ignores_tiny_outputs():
    """输出不足 100 token 的记录不参与吞吐：除出来几百秒全是噪声。"""
    rows = [_row(elapsed=100.0, comp=50), _row(elapsed=10.0, comp=1000)]
    m = al.analyze(rows)
    assert m["per_1k_tokens"] == 10.0


def test_verdict_points_at_output_when_correlated():
    rows = [_row(elapsed=10 + i * 10, comp=1000 + i * 1000) for i in range(6)]
    text = " ".join(al._verdict(al.analyze(rows)))
    assert "强相关" in text and "压输出" in text


def test_verdict_points_at_endpoint_when_uncorrelated():
    rows = [_row(elapsed=[80, 12, 95, 20, 88, 15][i], comp=1000 + i * 500)
            for i in range(6)]
    text = " ".join(al._verdict(al.analyze(rows)))
    assert "几乎无关" in text and "换模型" in text


def test_verdict_refuses_to_conclude_on_small_sample():
    text = " ".join(al._verdict(al.analyze([_row(elapsed=20.0)])))
    assert "样本不足" in text


def test_render_is_readable():
    m = al.analyze([_row(elapsed=30.0, comp=4000) for _ in range(6)])
    out = al.render(m)
    assert "P50" in out and "结论" in out and "1k 输出 token" in out


# ---------------------------------------------------------------- 窗口余量
def test_throughput_uses_totals():
    """吞吐用「总输出 ÷ 总耗时」：逐条比值的均值会被短输出那条拉飞。"""
    rows = [_row(elapsed=10.0, comp=2000), _row(elapsed=50.0, comp=10000)]
    assert al.analyze(rows)["throughput"] == pytest.approx(200.0)


def test_window_risk_flags_wrong_cap():
    """上限给太宽（写满耗时接近窗口）要判成风险，这是超时的真正机制。"""
    rows = [_row(elapsed=50.0, comp=10000) for _ in range(6)]     # 200 token/s
    m = al.analyze(rows, window=190, max_tokens=32000)
    assert m["risk"]["full_seconds"] == 160.0
    assert m["risk"]["margin"] == pytest.approx(1.19)
    text = " ".join(al._verdict(m))
    assert "上限给得太宽" in text


def test_window_risk_accepts_right_cap():
    rows = [_row(elapsed=50.0, comp=10000) for _ in range(6)]
    m = al.analyze(rows, window=190, max_tokens=16000)
    assert m["risk"]["margin"] == pytest.approx(2.38)
    assert "上限余量充足" in " ".join(al._verdict(m))


def test_window_risk_absent_without_cap():
    """没给上限就不算余量——不能拿一个猜的数字去下结论。"""
    m = al.analyze([_row(elapsed=20.0, comp=4000) for _ in range(6)], max_tokens=0)
    assert m["risk"] is None


def test_verdict_prefers_output_over_prompt():
    """输入对耗时几乎没影响（实测 r≈-0.13），结论不能建议去压 prompt。"""
    rows = [_row(elapsed=10 + i * 8, comp=2000 + i * 900,
                 prompt=20000 - i * 3000) for i in range(6)]
    text = " ".join(al._verdict(al.analyze(rows)))
    assert "强相关" in text


# ---------------------------------------------------------------- 端到端
def test_cli_reads_file_and_emits_json(tmp_path, capsys):
    p = tmp_path / "usage.jsonl"
    p.write_text("\n".join(json.dumps(_row(elapsed=t), ensure_ascii=False)
                           for t in (12, 40, 200)) + "\n半行坏数据\n",
                 encoding="utf-8")
    assert al.main(["--log", str(p), "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["timed"] == 3                        # 坏行跳过
    assert out["over_window"]["count"] == 1


def test_missing_file_is_not_an_error(tmp_path, capsys):
    assert al.main(["--log", str(tmp_path / "nope.jsonl")]) == 0
    assert "样本不足" in capsys.readouterr().out
