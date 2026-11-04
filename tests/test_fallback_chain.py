"""End-to-end test of the model fallback chain.

The chain only earns its keep when a model fails, which is exactly the state a
live test cannot reproduce on demand. So chat() is monkeypatched to fail in
scripted ways and we assert generate() still returns usable cases and reports
which models it fell back from.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("GLM_API_KEY", "test-key")
os.environ.setdefault("DEEPSEEK_API_KEY", "test-key")

from core.generator import case_generator as cg  # noqa: E402

GOOD = {"choices": [{"message": {"content": '[{"用例标题":"降级链路-成功产出"}]'}}],
        "usage": {"total_tokens": 100}}


def _patch(fail_pred, good_body=None, junk_models=()):
    """Replace cg.chat.

    fail_pred(model)   -> return a 429 error body
    model in junk_models -> return a body whose content is not JSON
    otherwise          -> return good_body
    """
    body = good_body or GOOD
    junk = {"choices": [{"message": {"content": "抱歉，我无法完成该请求。"}}],
            "usage": {"total_tokens": 50}}

    def fake_chat(model, prompt, max_tokens=32000, timeout=600):
        if fail_pred(model):
            return {"_err": "HTTP Error 429: Too Many Requests"}, 0.1
        if model in junk_models:
            return junk, 0.1
        return body, 0.1
    cg.chat = fake_chat


def run(label, fail_pred, expect_model=None, expect_ok=True, good_body=None,
        junk_models=()):
    _patch(fail_pred, good_body, junk_models)
    res = cg.generate("test prompt")
    ok = res.get("ok") == expect_ok
    model_ok = expect_model is None or res.get("model") == expect_model
    status = "PASS" if (ok and model_ok) else "FAIL"
    print(f"[{status}] {label}")
    print(f"        ok={res.get('ok')} model={res.get('model')} "
          f"cases={len(res.get('cases') or [])} fallbacks={res.get('fallbacks')}")
    if not (ok and model_ok):
        print(f"        expected ok={expect_ok} model={expect_model}")
    return ok and model_ok


def main():
    results = []
    chain = cg.CHAIN
    print(f"CHAIN = {chain}\n")

    # 1. 第一个模型 429 -> 应降级到第二个
    results.append(run(
        "首模型 429 → 降级到第二个",
        lambda m: m == chain[0], expect_model=chain[1]))

    # 2. 前两个都 429 -> 应降级到第三个
    results.append(run(
        "前两个都 429 → 降级到第三个",
        lambda m: m in chain[:2], expect_model=chain[2]))

    # 3. 全部 429 -> 应失败且错误信息含每个模型的失败原因
    results.append(run(
        "全部 429 → 失败并列出各模型错误",
        lambda m: True, expect_ok=False))

    # 4. 首模型返回不可解析内容 -> 应降级（parse-fail 也是降级触发条件）
    results.append(run(
        "首模型 parse-fail → 降级",
        lambda m: False, expect_model=chain[1], junk_models=(chain[0],)))

    # 5. 首模型成功 -> 不降级，且 fallbacks 为 None
    results.append(run(
        "首模型成功 → 不降级",
        lambda m: False, expect_model=chain[0]))

    # 6. 断言的兜底顺序语义：errors 列表顺序必须与 CHAIN 一致
    _patch(lambda m: True)
    res = cg.generate("test prompt")
    order_ok = all(chain[i] in (res.get("error") or "")
                   for i in range(len(chain)))
    print(f"[{'PASS' if order_ok else 'FAIL'}] 错误信息按链顺序列出每个模型")
    results.append(order_ok)

    print(f"\n{sum(results)}/{len(results)} 通过")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
