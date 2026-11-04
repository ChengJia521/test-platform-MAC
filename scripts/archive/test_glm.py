#!/usr/bin/env python3
"""Verify GLM API connectivity and discover which models the key can access."""

import json
import os
import sys
import urllib.error
import urllib.request

BASE = "https://open.bigmodel.cn/api/paas/v4"
KEY = os.environ.get("GLM_API_KEY", "").strip()

if not KEY:
    sys.exit("GLM_API_KEY not set")

# Masked display only - never print the full key.
print(f"key: {KEY[:6]}...{KEY[-4:]}  (len={len(KEY)})")
print()


def post(path, payload, timeout=60):
    req = urllib.request.Request(
        BASE + path,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {KEY}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "ignore")
    except Exception as e:  # noqa: BLE001
        return -1, str(e)


# Ordered cheapest-first so the free tier is confirmed before spending anything.
MODELS = [
    "glm-4-flash",
    "glm-4-flashx",
    "glm-4-air",
    "glm-4-airx",
    "glm-4-plus",
    "glm-4.5",
    "glm-4.6",
]

ok_models = []
for m in MODELS:
    payload = {
        "model": m,
        "messages": [{"role": "user", "content": "Reply with exactly: OK"}],
        "temperature": 0.1,
        "max_tokens": 16,
    }
    code, body = post("/chat/completions", payload)
    if code == 200 and isinstance(body, dict):
        try:
            content = body["choices"][0]["message"]["content"].strip()
        except (KeyError, IndexError):
            content = "<no content>"
        usage = body.get("usage", {})
        print(f"[OK ] {m:16} -> {content[:40]!r}  tokens={usage}")
        ok_models.append(m)
    else:
        msg = body if isinstance(body, str) else json.dumps(body, ensure_ascii=False)
        print(f"[ERR] {m:16} -> HTTP {code}  {msg[:160]}")

print()

if not ok_models:
    sys.exit("No model responded successfully - check the key or network.")

# Structured-output smoke test on the first working model: this is the capability
# the whole pipeline depends on (cases must come back machine-parseable).
probe = ok_models[0]
print(f"=== JSON structured-output probe ({probe}) ===")
schema_hint = (
    'Reply with ONLY a JSON array, no prose, no markdown fence. '
    'Each item: {"title": string, "steps": [string], "expected": string}. '
    'Produce 2 items about testing a login form.'
)
payload = {
    "model": probe,
    "messages": [{"role": "user", "content": schema_hint}],
    "temperature": 0.2,
    "max_tokens": 400,
}
code, body = post("/chat/completions", payload)
if code == 200 and isinstance(body, dict):
    raw = body["choices"][0]["message"]["content"]
    print("raw response:")
    print(raw[:800])
    cleaned = raw.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`")
        cleaned = cleaned.split("\n", 1)[1] if "\n" in cleaned else cleaned
        cleaned = cleaned.rsplit("```", 1)[0]
    try:
        data = json.loads(cleaned)
        print(f"\n[OK ] parsed JSON: {type(data).__name__} with {len(data)} item(s)")
        print(json.dumps(data, ensure_ascii=False, indent=2)[:600])
    except Exception as e:  # noqa: BLE001
        print(f"\n[WARN] could not parse as JSON: {e}")
else:
    msg = body if isinstance(body, str) else json.dumps(body, ensure_ascii=False)
    print(f"[ERR] probe failed: HTTP {code} {msg[:200]}")

print(f"\n=== usable models: {ok_models} ===")
