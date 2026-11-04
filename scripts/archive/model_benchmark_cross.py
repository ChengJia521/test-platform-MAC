#!/usr/bin/env python3
"""Head-to-head: GLM free chain vs DeepSeek vs Doubao, on the real PRD chapter.

The existing scripts/model_benchmark.py is hardwired to GLM's endpoint and key.
This one takes (provider, base, key) so a model is only judged on what it actually
returns. DeepSeek is called in NON-thinking mode: with thinking on, reasoning
tokens were 76-84% of the bill for GLM's z1/flashx line, and the task
(structured Chinese test cases) does not benefit from it.

Output: data/eval/benchmark_cross.json + a console table.
"""

import json
import os
import sys
import time
import urllib.request

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TARGET_CHAPTER = "3.1.1.1.1"
TARGET_SHEET = "1-车辆实时位置查询"
RELATED = ["3.1.1.4.1", "3.1.1.4.2", "3.3.1", "3.3.2", "3.4.2"]

# (id, provider, base, model, 元/M input, 元/M output, note)
CANDIDATES = [
    ("deepseek-flash", "deepseek", "https://api.deepseek.com/v1",
     "deepseek-flash", 1.0, 4.0, "非思考/空闲时段"),
    ("glm-5.3-flash", "glm", "https://open.bigmodel.cn/api/paas/v4",
     "glm-5.3-flash", 0.8, 2.8, "新用户2000万额度"),
    ("glm-4.5-air", "glm", "https://open.bigmodel.cn/api/paas/v4",
     "glm-4.5-air", 0.5, 2.0, "免费额度内"),
    ("glm-4.7-flash", "glm", "https://open.bigmodel.cn/api/paas/v4",
     "glm-4.7-flash", 0.0, 0.0, "永久免费"),
]

THEMES = {
    "登录/权限": ["登陆", "登录", "租户", "多用户", "菜单", "权限"],
    "下载中心/导出": ["下载中心", "导出", "csv", "处理中", "处理完成", "处理失败", "删除"],
    "车牌号格式校验": ["非法格式", "省份", "地市", "位数", "特殊字符", "XSS", "超长",
                     "为空", "空格", "大小写"],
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


def load_key(provider):
    k = os.environ.get(f"{provider.upper()}_API_KEY", "").strip()
    if not k:
        sys.exit(f"{provider.upper()}_API_KEY not set")
    return k


def chat(base, key, model, prompt, timeout=420, no_think=False):
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.2,
        "max_tokens": 16000,
    }
    # DeepSeek defaults to thinking ON; reasoning tokens were 65% of the bill
    # here and the task gains nothing from them. Ask for the non-thinking path.
    if no_think:
        payload["thinking"] = {"type": "disabled"}
    req = urllib.request.Request(
        base + "/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        method="POST")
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
        parts = [f"## 主章节 {TARGET_CHAPTER} "
                 f"{chapters[TARGET_CHAPTER]['title']}\n{main}"]
        for num in RELATED:
            if num in chapters:
                parts.append(f"## 关联章节 {num} "
                             f"{chapters[num]['title']}\n{chapters[num]['text']}")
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
    txt = "\n".join(
        str(c.get("用例标题", "")) + " " + str(c.get("预期结果", "")) + " "
        + " ".join(str(x) for x in (c.get("测试步骤") or []))
        for c in cases)
    lines = txt.split("\n")
    hit = {}
    for theme, kws in THEMES.items():
        hit[theme] = sum(1 for ln in lines if any(k in ln for k in kws))
    covered = sum(1 for v in hit.values() if v > 0)
    return hit, covered, len(THEMES)


def main():
    only = sys.argv[1:] or None
    chapters = json.load(open(os.path.join(BASE_DIR, "data/kb/prd_chapters.json"),
                              encoding="utf-8"))
    golden = json.load(open(os.path.join(BASE_DIR, "data/kb/golden_cases.json"),
                            encoding="utf-8"))
    keys = {}
    results = {}
    for cid, provider, base, model, pin, pout, note in CANDIDATES:
        if only and cid not in only:
            continue
        if provider not in keys:
            keys[provider] = load_key(provider)
        results[cid] = {"provider": provider, "model": model,
                        "price_in": pin, "price_out": pout, "note": note}
        for mode in ["baseline", "enriched"]:
            prompt = build_prompt(chapters, golden, mode)
            body, el = chat(base, keys[provider], model, prompt,
                            no_think=(provider == "deepseek"))
            rec = {"mode": mode}
            if "_err" in body:
                rec["error"] = body["_err"]
                print(f"{cid:18} {mode:9} ERR {body['_err'][:70]}")
            else:
                raw = body["choices"][0]["message"]["content"]
                data = parse_json(raw)
                u = body.get("usage", {})
                tin = u.get("prompt_tokens", 0)
                tout = u.get("completion_tokens", 0)
                think = u.get("completion_tokens_details", {}).get(
                    "reasoning_tokens", 0)
                rec.update({
                    "elapsed": round(el, 1), "tokens": u.get("total_tokens"),
                    "tok_in": tin, "tok_out": tout, "think": think,
                    "cost_cny": round(tin * pin / 1e6 + tout * pout / 1e6, 4),
                })
                if data is None:
                    rec["cases"] = 0
                    print(f"{cid:18} {mode:9} PARSE-FAIL {el:.0f}s "
                          f"tok={u.get('total_tokens')}")
                else:
                    hit, cov, tot = score(data)
                    rec.update({"cases": len(data), "data": data,
                                "theme_hit": hit, "theme_covered": cov})
                    print(f"{cid:18} {mode:9} cases={len(data):>3} {el:6.1f}s "
                          f"tok={u.get('total_tokens'):>6} think={think:>6} "
                          f"themes={cov}/{tot} cost=¥{rec['cost_cny']}")
            results[cid][mode] = rec

    out = os.path.join(BASE_DIR, "data/eval/benchmark_cross.json")
    # 用例正文另存，指标文件保持小到可以直接读。
    for cid, modes in results.items():
        for rec in modes.values():
            if isinstance(rec, dict):
                rec.pop("data", None)
    json.dump(results, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(f"\nsaved -> {out}")

    print("\n=== 汇总（enriched 模式）===")
    print(f"{'模型':<18}{'条数':>5}{'耗时s':>8}{'总tok':>8}{'思考tok':>9}"
          f"{'思考占比':>9}{'主题':>6}{'成本¥':>9}")
    for cid, r in results.items():
        m = r.get("enriched", {})
        if "error" in m:
            print(f"{cid:<18}  ERROR {m['error'][:40]}")
            continue
        if not m.get("tokens"):
            print(f"{cid:<18}  PARSE-FAIL")
            continue
        share = f"{m['think']/m['tokens']*100:.0f}%" if m["tokens"] else "-"
        print(f"{cid:<18}{m['cases']:>5}{m['elapsed']:>8}{m['tokens']:>8}"
              f"{m['think']:>9}{share:>9}{m.get('theme_covered',0):>4}/8"
              f"{m['cost_cny']:>9}")


if __name__ == "__main__":
    main()
