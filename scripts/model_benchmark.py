#!/usr/bin/env python3
"""Controlled benchmark: baseline vs enriched input, across candidate models.

Baseline  = only the single PRD chapter (what the first probe did).
Enriched  = main chapter + related chapters (export/download-center, global
            prompts, error prompts, security) + an explicit test-type checklist
            + cross-module recalled golden cases.

Scored against the 48 real human-written cases for this module.
"""

import json
import os
import sys
import time
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import kb_store  # noqa: E402  金样例按项目分文件，统一走知识库层

BASE = "https://open.bigmodel.cn/api/paas/v4"
TARGET_CHAPTER = "3.1.1.1.1"
TARGET_SHEET = "1-车辆实时位置查询"

# Related chapters that carry requirements the single-chapter input missed.
RELATED = ["3.1.1.4.1", "3.1.1.4.2", "3.3.1", "3.3.2", "3.4.2"]

MODELS = ["glm-5.3-flashx", "glm-5.3-flash", "glm-4.7-flashx", "glm-4.5-air"]

# Themes the human cases actually cover; used for coverage scoring.
THEMES = {
    "登录/权限": ["登陆", "登录", "租户", "多用户", "菜单", "权限"],
    "下载中心/导出": ["下载中心", "导出", "csv", "处理中", "处理完成", "处理失败", "删除"],
    "车牌号格式校验": ["非法格式", "省份", "地市", "位数", "特殊字符", "XSS", "超长", "为空", "空格", "大小写"],
    "车牌颜色规则": ["车牌颜色", "黄绿", "蓝色", "黄色", "自动填充", "自动判定"],
    "在线/离线状态": ["在线", "离线", "无实时位置", "不存在", "暂无"],
    "异常/降级": ["报错", "超时", "网络", "加载失败", "坐标异常", "服务异常", "异常"],
    "方向/边界": ["方向", "360", "边界"],
    "交互细节": ["enter", "防抖", "缓存", "多次点击", "重复"],
}

CHECKLIST = """必须覆盖以下测试类型（如本章节涉及）：
1. 正常流程 2. 边界值 3. 字段格式校验 4. 必填校验 5. 大小写/空格等输入容错
6. 异常与降级（服务异常/超时/网络断开/地图加载失败/坐标异常）
7. 权限与数据隔离（登录态、租户隔离）
8. 导出与下载中心（异步处理、状态流转、删除、多次下载、数据隔离）
9. 安全（XSS注入、超长字符串、敏感信息不暴露）
10. UI交互细节（防抖、缓存、方向边界值0°/360°）"""


def load_key():
    k = os.environ.get("GLM_API_KEY", "").strip()
    if not k:
        sys.exit("GLM_API_KEY not set")
    return k


def chat(key, model, prompt, max_tokens=24000, timeout=420):
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.2,
        "max_tokens": max_tokens,
    }
    req = urllib.request.Request(
        BASE + "/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        method="POST",
    )
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode()), time.time() - t0
    except Exception as e:  # noqa: BLE001
        return {"_err": str(e)[:160]}, time.time() - t0


def parse_json(raw):
    t = raw.strip()
    if t.startswith("```"):
        t = t.split("\n", 1)[1] if "\n" in t else t[3:]
        t = t.rsplit("```", 1)[0]
    t = t.strip()
    try:
        return json.loads(t)
    except Exception:  # noqa: BLE001
        s, e = t.find("["), t.rfind("]")
        if s != -1 and e > s:
            try:
                return json.loads(t[s:e + 1])
            except Exception:  # noqa: BLE001
                pass
    return None


def build_prompt(chapters, golden, mode):
    main = chapters[TARGET_CHAPTER]["text"]
    g_all = golden[TARGET_SHEET]["cases"]
    rich = [c for c in g_all if len(str(c.get("测试步骤", ""))) > 20][:5]

    if mode == "baseline":
        ctx = f"## 需求原文\n{main}"
        samples = rich[:3]
    else:
        parts = [f"## 主章节 {TARGET_CHAPTER} {chapters[TARGET_CHAPTER]['title']}\n{main}"]
        for num in RELATED:
            if num in chapters:
                parts.append(
                    f"## 关联章节 {num} {chapters[num]['title']}\n{chapters[num]['text']}"
                )
        # Cross-module recall: real cases about login/download-center, which the
        # single-chapter input structurally cannot produce.
        others = []
        for sheet, data in golden.items():
            if sheet == TARGET_SHEET:
                continue
            for c in data["cases"]:
                t = str(c.get("用例标题", ""))
                if any(k in t for k in ["下载中心", "登陆", "登录", "导出", "隔离"]):
                    others.append(c)
                if len(others) >= 4:
                    break
            if len(others) >= 4:
                break
        samples = rich + others
        ctx = "\n\n".join(parts) + f"\n\n## 测试类型清单（必须覆盖）\n{CHECKLIST}"

    sb = "\n\n".join(json.dumps(s, ensure_ascii=False) for s in samples)
    return f"""你是资深测试工程师，为「物流车船轨迹可视化查询系统」编写功能测试用例。

{ctx}

## 团队已有用例风格参考（严格对齐其粒度与措辞）
{sb}

## 生成要求
1. 覆盖上述需求涉及的全部功能点。
2. 一条用例只验证一个测试点。
3. 测试步骤用"1. 2. 3."编号，写明具体操作和明确数据。
4. 预期结果必须可判定，写具体文案或数值，禁止"正常显示"这类模糊描述。
5. 前置条件只写业务状态。
6. 生成 30~40 条。

只输出JSON数组，字段：用例标题、前置条件、测试步骤(数组)、预期结果。"""


def score(cases):
    """Coverage over the themes the human cases actually cover."""
    txt = "\n".join(
        str(c.get("用例标题", "")) + " " + str(c.get("预期结果", "")) + " "
        + " ".join(str(x) for x in (c.get("测试步骤") or []))
        for c in cases
    )
    lines = txt.split("\n")
    hit = {}
    for theme, kws in THEMES.items():
        hit[theme] = sum(1 for ln in lines if any(k in ln for k in kws))
    covered = sum(1 for v in hit.values() if v > 0)
    return hit, covered, len(THEMES)


def main():
    key = load_key()
    chapters = json.load(open("data/kb/prd_chapters.json", encoding="utf-8"))
    project = sys.argv[1] if len(sys.argv) > 1 else ""
    golden = kb_store.load_kb("golden_cases", project)

    results = {}
    for model in MODELS:
        results[model] = {}
        for mode in ["baseline", "enriched"]:
            prompt = build_prompt(chapters, golden, mode)
            body, el = chat(key, model, prompt)
            rec = {"mode": mode}
            if "_err" in body:
                rec["error"] = body["_err"]
                print(f"{model:18} {mode:9} ERR {body['_err'][:70]}")
            else:
                raw = body["choices"][0]["message"]["content"]
                data = parse_json(raw)
                u = body.get("usage", {})
                rec.update({
                    "elapsed": round(el, 1),
                    "tokens": u.get("total_tokens"),
                    "think": u.get("completion_tokens_details", {}).get("reasoning_tokens", 0),
                })
                if data is None:
                    rec["cases"] = 0
                    print(f"{model:18} {mode:9} PARSE-FAIL {el:.0f}s tok={u.get('total_tokens')}")
                else:
                    rec["cases"] = len(data)
                    rec["data"] = data
                    hit, cov, tot = score(data)
                    rec["theme_hit"] = hit
                    rec["theme_covered"] = cov
                    print(f"{model:18} {mode:9} cases={len(data):>3} {el:6.1f}s "
                          f"tok={u.get('total_tokens'):>6} themes={cov}/{tot}")
            results[model][mode] = rec

    # 用例正文单独存：benchmark.json 只留指标。混在一起的话，想读几个汇总数字
    # 就得把上百 KB 正文一起拉进上下文。
    cases = _split_cases(results)
    with open("data/eval/benchmark_cases.json", "w", encoding="utf-8") as f:
        json.dump(cases, f, ensure_ascii=False, indent=1)
    with open("data/eval/benchmark.json", "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)
    print("\nsaved -> data/eval/benchmark.json (+ benchmark_cases.json)")


def _split_cases(results: dict) -> dict:
    """Move rec['data'] out into its own {model: {mode: cases}} structure."""
    cases: dict = {}
    for model, modes in results.items():
        for mode, rec in modes.items():
            if isinstance(rec, dict) and rec.get("data"):
                cases.setdefault(model, {})[mode] = rec.pop("data")
    return cases


if __name__ == "__main__":
    main()
