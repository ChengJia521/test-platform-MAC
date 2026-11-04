"""缺陷闭环 Webhook 推送的回归（阶段4）。

全部离线：HTTP 用注入的 `sender` 替身，state/产物都落 tmp_path，不碰真实目录。
锁的四条行为：
- 默认关闭：`enabled=false` 时既不推也不写产物；
- 模板三选一：禅道/云效/自研的字段名不同但语义齐（标题/详情/严重度/指纹）；
- 分类白名单：用例缺陷、数据依赖不推（推给开发是噪音）；
- 指纹幂等：同一条失败第二次 skip；失败**不**写 state（下次还会重试）。
"""

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core import defect_push as dp  # noqa: E402

# 四条失败，分别落进：定位层级 / 断言 / 地图依赖 / 用例缺陷（最后一类不推）
FAILS = [
    {"nodeid": "script.py::test_40_字段校验车牌号为空[chromium]",
     "message": "找不到字段「表格」\nwaiting for locator(\"table\")"},
    {"nodeid": "script.py::test_66_开始时间不能为空[chromium]",
     "message": "Locator expected to have Value '2026-10-01'\nActual value: 2026-10-02"},
    {"nodeid": "script.py::test_60_地图车辆图标[chromium]",
     "message": "等待目标可交互失败：地图 canvas 上的车辆图标\nLocator.wait_for: Timeout 15000ms"},
    {"nodeid": "script.py::test_79_结果列表页逐条选中[chromium]",
     "message": "Locator expected to contain text '结果列表'\nActual value: "},
]


def _run(tmp_path, fails=None) -> str:
    run = tmp_path / "run1"
    run.mkdir(exist_ok=True)
    (run / "result.json").write_text(json.dumps(
        {"total": 4, "passed": 0, "failed": 4,
         "failures": fails if fails is not None else FAILS},
        ensure_ascii=False), encoding="utf-8")
    return str(run)


def _cfg(tmp_path, **kw) -> str:
    cfg = {"enabled": True, "dry_run": True, "template": "generic",
           "url": "http://example.invalid/hook", "state_file":
           str(tmp_path / "state.json")}
    cfg.update(kw)
    p = tmp_path / "defect_webhook.json"
    p.write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
    return str(p)


def test_default_config_is_off_and_dry_run():
    cfg = dp.default_config()
    assert cfg["enabled"] is False and cfg["dry_run"] is True
    assert cfg["dedupe"] is True
    assert "用例缺陷" not in cfg["push_categories"]
    assert "数据依赖" not in cfg["push_categories"]
    # token 只认环境变量名，配置文件里不留明文
    assert cfg["token_env"] == "DEFECT_WEBHOOK_TOKEN"


def test_load_config_merges_missing_keys(tmp_path):
    p = tmp_path / "c.json"
    p.write_text(json.dumps({"enabled": True, "template": "zentao"}), encoding="utf-8")
    cfg = dp.load_config("", str(p))
    assert cfg["enabled"] is True and cfg["template"] == "zentao"
    assert cfg["timeout"] == 8 and cfg["push_categories"]     # 缺省项补齐
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    assert dp.load_config("", str(bad))["enabled"] is False    # 坏文件当没配


def test_fingerprint_ignores_noise_but_keeps_case():
    a = {"case": "x.py::test_40_字段校验[chromium]", "category": "定位层级",
         "element": "表格", "why": "第 3 行不存在"}
    b = {"case": "x.py::test_40_字段校验[chromium]", "category": "定位层级",
         "element": "表格", "why": "第  4 行不存在"}
    c = {"case": "x.py::test_41_别的[chromium]", "category": "定位层级",
         "element": "表格", "why": "第 3 行不存在"}
    assert dp.fingerprint(a) == dp.fingerprint(b)   # 数字/空白是噪声
    assert dp.fingerprint(a) != dp.fingerprint(c)   # 用例不同就是不同缺陷
    assert len(dp.fingerprint(a)) == 16


def test_build_payload_three_templates(tmp_path):
    run = _run(tmp_path)
    diag = dp._dd.diagnose_failures(run)
    item = diag["items"][0]
    z = dp.build_payload(item, "zentao", dp.default_config(), run)
    y = dp.build_payload(item, "yunxiao", dp.default_config(), run)
    g = dp.build_payload(item, "generic", dp.default_config(), run)
    assert {"product", "title", "steps", "severity", "pri"} <= set(z)
    assert {"subject", "description", "workitemTypeIdentifier"} <= set(y)
    assert {"title", "detail", "fingerprint", "source_run"} <= set(g)
    assert g["fingerprint"] == dp.fingerprint(item)
    assert "所属用例" in g["detail"] and "运行目录" in g["detail"]
    # 未知模板退回 generic，不抛
    assert "fingerprint" in dp.build_payload(item, "nope", {}, run)


def test_push_disabled_writes_nothing(tmp_path):
    run = _run(tmp_path)
    cfg = _cfg(tmp_path, enabled=False)
    out = dp.push(run, "", cfg, sender=lambda *a: {"ok": True, "code": 200, "body": ""})
    assert out["enabled"] is False and out["pushed"] == 0
    assert out["artifact"] == ""                       # 连产物都不写
    assert not os.path.exists(os.path.join(run, "defect_push.json"))


def test_push_dry_run_filters_categories_and_writes_artifact(tmp_path):
    run = _run(tmp_path)
    sent = []
    out = dp.push(run, "", _cfg(tmp_path),
                  sender=lambda u, b, c: sent.append(b) or {"ok": True, "code": 200})
    assert out["dry_run"] is True
    assert out["total"] == 4
    assert out["pushed"] == 3 and out["skipped"] == 1       # 用例缺陷被挡
    assert sent == []                                      # dry-run 绝不发请求
    actions = [i["action"] for i in out["items"]]
    assert "skipped-category" in actions and "dry-run" in actions
    assert out["by_cat"] == {"定位层级": 1, "断言": 1, "地图依赖": 1, "用例缺陷": 1}
    art = json.load(open(out["artifact"], encoding="utf-8"))
    assert art["total"] == 4
    assert any(i.get("payload") for i in art["items"])      # payload 可供人核对
    assert not os.path.exists(str(tmp_path / "state.json"))  # dry-run 不记指纹


def test_push_dedupe_skips_second_time(tmp_path):
    run = _run(tmp_path)
    cfg = _cfg(tmp_path, dry_run=False)
    sent = []

    def sender(url, body, c):
        sent.append(body)
        return {"ok": True, "code": 200, "body": "{}"}

    first = dp.push(run, "", cfg, sender=sender)
    assert first["pushed"] == 3 and first["failed"] == 0 and len(sent) == 3
    state = json.load(open(str(tmp_path / "state.json"), encoding="utf-8"))
    assert len(state["pushed"]) == 3                    # 只有成功的才记

    second = dp.push(run, "", cfg, sender=sender)       # 同一 run 再推一次
    assert second["pushed"] == 0 and second["skipped"] == 4
    assert len(sent) == 3                              # 未发出新请求 = 没开重复单


def test_push_failure_is_retried_next_time(tmp_path):
    run = _run(tmp_path)
    cfg = _cfg(tmp_path, dry_run=False)
    fail = lambda u, b, c: {"ok": False, "code": 500, "body": "boom"}   # noqa: E731
    out = dp.push(run, "", cfg, sender=fail)
    assert out["failed"] == 3 and out["pushed"] == 0 and out["ok"] is False
    assert not os.path.exists(str(tmp_path / "state.json"))   # 失败不写 state
    ok = lambda u, b, c: {"ok": True, "code": 200, "body": ""}           # noqa: E731
    again = dp.push(run, "", cfg, sender=ok)
    assert again["pushed"] == 3                        # 下次仍会重试


def test_push_refuses_when_url_missing(tmp_path):
    run = _run(tmp_path)
    out = dp.push(run, "", _cfg(tmp_path, dry_run=False, url=""))
    assert out["ok"] is False and "url" in out["note"]


# ------------------------------------------------- 失败明细来源（真机唯一可信口径）
def test_load_failures_falls_back_to_allure(tmp_path):
    """`result.json` 只有计数没有明细 → 必须能读 allure-results。

    真机 run 210009 的 result.json 里根本没有 `failures` 键；只读它等于
    「永远 0 条失败」，缺陷推送就成了摆设。
    """
    run = tmp_path / "r"
    (run / "report" / "allure-results").mkdir(parents=True)
    (run / "result.json").write_text(json.dumps(
        {"total": 2, "passed": 0, "failed": 2}), encoding="utf-8")
    for i, st in enumerate(("failed", "passed")):
        (run / "report" / "allure-results" / ("%d-result.json" % i)).write_text(
            json.dumps({"name": "test_%02d_x[chromium]" % i, "status": st,
                        "statusDetails": {"message": "找不到字段「表格」"}},
                       ensure_ascii=False), encoding="utf-8")
    rows = dp._dd.load_failures(str(run))
    assert len(rows) == 1 and rows[0]["status"] == "failed"
    assert "test_00_x" in rows[0]["nodeid"]
    diag = dp._dd.diagnose_failures(str(run))
    assert diag["total"] == 1


def test_load_failures_prefers_result_json(tmp_path):
    """result.json 里有 failures 时以它为准（手工/老记录口径不被覆盖）。"""
    run = _run(tmp_path)
    rows = dp._dd.load_failures(run)
    assert len(rows) == 4 and rows[0]["nodeid"].endswith("[chromium]")


def test_data_gap_is_classified_out_of_product_defects():
    """「未通过列表里没有这一行」= 数据文件缺场景，不能当产品缺陷推给开发。"""
    assert dp._dd.is_data_gap("【数据缺口】未通过列表里没有「开始时间为空」这一行")
    assert dp._dd.is_data_gap(
        "未通过列表里没有「查询时间跨度>7天」这一行；实际行：行号 车牌号")
    assert not dp._dd.is_data_gap("Locator expected to have Value 'A'")
    assert "数据依赖" not in dp.default_config()["push_categories"]

