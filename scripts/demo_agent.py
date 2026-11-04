"""验证 testcase_generator_agent：给一段 PRD，打印走过的工具步骤、
最终用例条数与质量门结果。

用法（在 test-platform 目录下）：
    .venv/Scripts/python.exe scripts/demo_agent.py

可用环境变量覆盖：
    DEMO_MODEL          主模型，例如 glm:glm-4.5-air / deepseek:deepseek-flash
    DEMO_MAX_ITERATIONS  最大轮次，默认 8（与 graph.DEFAULT_MAX_ITERATIONS 一致）
    DEMO_PRD_FILE      用指定文件里的文本当输入（UTF-8）
"""

from __future__ import annotations

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

SAMPLE_PRD = """3.1.1 用户登录
3.1.1.1 功能描述
用户输入账号和密码登录物流车船轨迹可视化查询系统，校验通过后进入系统首页。
3.1.1.2 输入项
| 字段 | 类型 | 必填 | 说明 |
| 账号 | 字符串 | 是 | 4-20 位，仅支持字母、数字、下划线 |
| 密码 | 字符串 | 是 | 6-20 位 |
| 验证码 | 字符串 | 否 | 连续错误 3 次后出现 |
3.1.1.3 业务规则
1、账号与密码匹配时登录成功，跳转系统首页
2、密码错误时提示「账号或密码错误」
3、账号不存在时提示「账号不存在」
4、连续错误 3 次锁定账号 5 分钟，提示「账号已锁定，请 5 分钟后重试」
5、未登录直接访问其他页面时跳转登录页
"""


def _load_dotenv() -> None:
    path = os.path.join(ROOT, ".env")
    if not os.path.exists(path):
        return
    for line in open(path, encoding="utf-8"):
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip())


def main() -> int:
    _load_dotenv()

    model = os.environ.get("DEMO_MODEL", "").strip()
    if model:
        import core.agents.case_agent.llm as llm_mod
        llm_mod.AGENT_MODEL = model

    max_iterations = int(os.environ.get("DEMO_MAX_ITERATIONS", "8"))

    from core.agents.case_agent import graph as agent_graph
    from core.agents.case_agent.llm import AGENT_MODEL

    print(f"主模型：{AGENT_MODEL}   最大轮次：{max_iterations}")
    print("=" * 62)

    # 演示产物落评估区（data/eval/_tmp_projects/），跑完自动删——
    # 以前这里直接往 data/projects/演示项目/ 写，每跑一次留一个壳。
    from core import eval_area
    keep = "--keep" in sys.argv
    with eval_area.temp_projects("demo_agent", keep=keep):
        result = agent_graph.run(SAMPLE_PRD, max_iterations=max_iterations,
                                 project="演示项目", kind="ui")

    print("Agent 走过的步骤：")
    for i, step in enumerate(result["steps"], 1):
        print(f"  {i:>2}. {step}")

    print("-" * 62)
    print(f"最终用例条数：{result['count']}")

    quality = result["quality"]
    if quality is None:
        print("质量门结果：没有可校验的用例")
    else:
        print(f"质量门结果：pass={quality['pass']}  "
              f"达标 {quality['clean']}/{quality['total']}  "
              f"命中规则={quality['by_rule']}")
        for item in quality["flagged"]:
            print(f"    - 第 {item['idx'] + 1} 条 {item['title']}："
                  f"{list(item['issues'].values())}")

    print("-" * 62)
    print(f"结束原因：{result['end_reason']}（共 {result['iteration']} 轮）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
