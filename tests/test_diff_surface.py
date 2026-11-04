"""diff_surface：代码变更面解析（吸收 V3.2 diff-to-cases 纪律）。"""

from __future__ import annotations

from core.generator import diff_surface as ds

DIFF = """diff --git a/app.py b/app.py
--- a/app.py
+++ b/app.py
@@ -10,6 +10,9 @@
 def existing():
     pass
+
+@app.route("/api/orders", methods=["POST"])
+def create_order():
+    return ok()

-@app.route("/api/old", methods=["GET"])
 def gone():
     pass
"""


def test_files_extracted():
    s = ds.parse(DIFF)
    assert "app.py" in s["files"] and not s["empty"]


def test_route_with_method_detected():
    s = ds.parse(DIFF)
    assert {"method": "POST", "path": "/api/orders", "added": True} \
        in s["routes"]


def test_removed_route_not_reported_as_added():
    """/api/old 只在 - 行——变更面只认新增行（改了什么）。"""
    s = ds.parse(DIFF)
    assert all(r["path"] != "/api/old" for r in s["routes"])


def test_funcs_detected():
    s = ds.parse(DIFF)
    assert "create_order" in s["funcs"]


def test_framework_annotations():
    """Java/JS 框架注解与路由注册同样命中（语言模式）。"""
    s = ds.parse("+++ b/X.java\n+    @PostMapping(\"/v1/save\")\n"
                 "+    router.get(\"/v1/list\", handler)")
    paths = {r["path"] for r in s["routes"]}
    assert "/v1/save" in paths and "/v1/list" in paths


def test_empty_diff_is_empty():
    s = ds.parse("")
    assert s["empty"] and ds.facts_for_prompt(s) == ""


def test_prompt_has_no_invented_values():
    """注入文本只陈述事实 + 纪律要求，不出现编造的参数/取值。"""
    text = ds.facts_for_prompt(ds.parse(DIFF))
    assert "涉及接口路由" in text and "POST /api/orders" in text
    assert "【待确认】" in text or "待确认" in text
    assert "禁止编造" in text


def test_prompt_skip_when_no_routes_only_funcs():
    s = ds.parse("+++ b/a.py\n+def helper():\n+    pass")
    text = ds.facts_for_prompt(s)
    assert "涉及函数" in text and "接口路由" not in text


def test_word_swap_identical_shape():
    """换路由名/函数名：结构与纪律要求逐字一致（语言模式机械拦）。"""
    t1 = ds.facts_for_prompt(ds.parse(DIFF))
    diff2 = DIFF.replace("/api/orders", "/api/x").replace(
        "create_order", "make_x")
    t2 = ds.facts_for_prompt(ds.parse(diff2))
    for t in (t1, t2):
        assert t.count("【待确认】") == t.count("【待确认】")  # 稳定
    import re
    n1 = re.sub(r"/api/\w+|create_order|make_x|app\.py", "X", t1)
    n2 = re.sub(r"/api/\w+|create_order|make_x|app\.py", "X", t2)
    assert n1 == n2


def test_has_diff_recognizes_real_diff_only():
    """贴 diff 才启用变更面注入；贴文件正文/普通需求必须判为否（行为不变）。"""
    assert ds.has_diff(DIFF) is True
    # 只有 +++ 头没有 @@ 块：不是 diff（可能只是 Markdown 分隔线或文本）
    assert ds.has_diff("+++ b/app.py\n普通一行\n") is False
    # 只有 @@ 没有文件头
    assert ds.has_diff("@@ -1,2 +1,3 @@\n+x = 1\n") is False
    # 文件头 + @@ 但全是上下文行（没有增删）
    assert ds.has_diff("+++ b/app.py\n@@ -1,2 +1,2 @@\n a\n b\n") is False
    assert ds.has_diff("") is False and ds.has_diff(None) is False
