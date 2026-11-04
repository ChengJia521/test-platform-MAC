"""观察类步骤（「查看某某」）：读数留证，不产 TODO。

## 为什么要有这个模块

UI 自动化里「查看「某字段」的填充值」「查看结果列表第 6 行的失败原因」这类步骤**没有动作**
可执行——人工测试也只是看一眼。它们的判定责任在同一步的预期断言上。
以前这类句子全部落到兜底 TODO（`# TODO 手工补充: 查看…`），后果有两个：

1. 报告里待办数虚高：`查看XXX` 混在「按钮名没写明」「元素定位不到」里，
   人工要补的清单一半根本没东西可补；
2. 真缺口被稀释：canvas 呈现层、缺定位器这些真需要人的项，和「看一眼」同权重。

## 判定只认语言模式，不认业务词

- 句中出现观察动词（查看/观察/确认/核对/比对/记录/读取）；
- **末段分句**（按逗号分号切开后的最后一句）里没有任何动作动词。

「上传后查看结果」这种「时序 + 观察」也算：`上传后` 是观察时机，不是本步动作，
否则「点击上传并查看提示」会被误判成观察类、把点击吞掉。

## 边界（宁可留下 TODO，也不吞动作）

- 末段含动作词（含「返回」「导出」「提交」这类容易被当时序词的）→ 不是观察类；
- 含 canvas 呈现层原因、缺定位器的句子根本走不到本函数（前面分支已接管）；
- 本模块只在**兜底处**被调用：前面的动作分支都没接住，才轮到这里判定。
"""

from __future__ import annotations

import re

from core.ui.data_files import _quote
from core.ui.syntax_guard import one_line

# 观察动词：出现即说明这句的语义是「看」，不是「做」。
_OBS_RE = re.compile(r"查看|观察|确认|核对|比对|记录|读取")

# 动作动词：命中任何一个就不是观察类（这句有真动作要做）。
# 只收「一定是动作」的词；「查询」「筛选」这种既可能是动作也可能是时序的，
# 由 _TIME 先剥掉「查询后」再判，剥不掉的按动作处理（保守）。
_ACT = ("点击", "单击", "点选", "双击", "右键", "输入", "填写", "选择", "勾选",
        "上传", "下载", "进入", "打开", "切换", "刷新", "设置", "清空",
        "拖动", "滚动", "悬浮", "拖拽", "返回", "登录", "退出", "保存",
        "提交", "导入", "导出", "复制", "粘贴", "删除", "关闭", "确认删除")

# 时序短语：只说明「什么时候看」，不是本步动作。
_TIME = re.compile(r"(?:点击|上传|返回|查询|下载|进入|打开|切换|刷新|登录|处理|校验"
                   r"|取值|操作|提交)(?:之)?(?:后|完成|完后)")

_SPLIT = re.compile(r"[，,；;。]")

# 动作词的名词化：「下载记录列表」「上传日志」「导出任务」里的动作词是修饰语，
# 指的是一个**看的地方**，不是要执行的动作。不剥掉的话「查看下载记录列表」会被
# 判成「有下载动作」而永远落 TODO（2026-11-03 实测 1 条）。
# 只认这几个固定的名词后缀：改写成中性词后仍含动作词（如「查看并下载报表」）
# 就照旧按动作处理，不会吞掉真动作。
_NOUN_TAIL = re.compile(r"(?:下载|上传|导出|导入)"
                        r"(?:记录|列表|中心|任务|日志|历史|结果|明细|按钮|页签|页|文件|的)")


def is_observe(step) -> bool:
    """这句是不是「纯观察、无动作」的步骤。"""
    s = str(step or "").strip()
    if not s or "\n" in s:
        return False
    body = _TIME.sub("", _NOUN_TAIL.sub("条目", s))
    parts = [p for p in _SPLIT.split(body) if p.strip()]
    if not parts:
        return False
    tail = parts[-1]
    if not _OBS_RE.search(tail):
        # 末段没有观察动词：只有单分句时才有资格（多分句说明后半句是别的动作，
        # 那是链式翻译的活，不该在这里被吞成观察）。
        if len(parts) > 1 or not _OBS_RE.search(body):
            return False
        tail = body
    return not any(w in tail for w in _ACT)


def line(step) -> str:
    """产出脚本语句：读可见文本留证（判定交给同一步的断言）。"""
    label = one_line(str(step or ""))[:40]
    return ("    _observe(page, %s)"
            "  # 观察类步骤：读数留证，判定见本步断言" % _quote(label))


OBSERVE_HELPERS = '''
# —— 观察类步骤（通用层）：读可见文本留证，不做判定 ——
_OBSERVED = []


def _observe(page, label, timeout=5000):
    """观察类步骤：读当前页面可见文本并留证。

    这类步骤没有动作可执行（人工测试也是「看一眼」），判定责任在本步的预期断言。
    留证有两处用途：报告里能看到「实际读到了什么」；断言误红时不用重跑就能判断
    是页面没进目标视图，还是断言本身写错。落盘 files 一行一条，Tab 分隔。
    """
    try:
        txt = page.locator("body").inner_text(timeout=timeout)
    except Exception:                          # noqa: BLE001  页面抖动/上下文销毁
        txt = ""
    txt = " ".join(str(txt).split())[:400]
    _OBSERVED.append({"label": str(label), "text": txt})
    try:
        os.makedirs(_SCREENSHOT_DIR, exist_ok=True)
        with open(os.path.join(_SCREENSHOT_DIR, "observed.txt"),
                  "a", encoding="utf-8") as f:
            f.write("%s\\t%s\\n" % (str(label)[:60], txt[:200]))
    except Exception:                          # noqa: BLE001
        pass
    return txt
'''
