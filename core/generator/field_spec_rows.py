"""字段规格的**行级判定**：这一行是表头、是功能行，还是真的在描述一个字段。

从 `field_spec` 拆出来（那个文件又顶到 319 行）。判定只依赖表格列结构（首列/控件列/
必填列）与文档结构标签，**不认业务词**——换一份 PRD、换一个项目，判据不变。
`field_spec` 按老名字转出，调用方与测试不用改。
"""

from __future__ import annotations

import re

from core.generator.field_spec_words import _CTRL_KWS, _STRUCT_LABELS

# 表头行的列名停用词：整行只有这些词 → 是表头不是字段（否则「字段/必填/规格」
# 这一行会被当成一个叫「字段」的必填字段，凭空多出一条用例）。
_HEADER_TOKENS = {"字段", "字段名", "列名", "参数", "属性", "名称", "项目", "说明",
                  "必填", "必输", "可选", "选填", "是", "否", "y", "n", "规格",
                  "类型", "控件", "示例", "取值", "长度", "备注", "校验", "限制",
                  "格式", "多选", "单选", "文本", "数字", "下拉", "上传", "输入框"}

# 表格里「是否必填」单独占一列，值只是「是」——文字模式认不出来，按列判定。
_REQUIRED_CELL = {"是", "必填", "必输", "y", "yes", "true", "√", "✔"}


def _tight(name: str) -> str:
    """字段名里的排版空格压掉：「订单金额 合计」是原文档换行留的空格，不是名字的
    一部分（不压会把空格一路带进用例标题「订单金额 合计-输入负数时被拦截」）。"""
    return re.sub(r"(?<=[^\x00-\x7f])\s+(?=[^\x00-\x7f])", "", str(name or "")).strip()


def _cells(line: str) -> list[str]:
    """markdown 表格行 → 单元格列表；不是表格行返回空。"""
    raw = str(line or "").strip()
    if "|" not in raw:
        return []
    return [c.strip() for c in raw.strip("|").split("|")]


def _is_header(name: str, body: str) -> bool:
    """整行都是列名停用词 → 表头行，不是字段规格。"""
    toks = [t for t in re.split(r"[\s/、,，|｜]+", f"{name} {body}") if t]
    return bool(toks) and all(t.lower() in _HEADER_TOKENS for t in toks)


# 功能清单表的格值：只打勾/横线，不写约束。和「是否必填」用同一批标记，
# 但这里看的是**整行**——字段表最多一列打勾，功能清单表行行都是勾。
_CHECK_CELLS = _REQUIRED_CELL | {"—", "–", "--", "-", "×", "✗", "○", "●", "/", ""}
_CTRL_CELL_RE = re.compile(r"输入|下拉|选择|文本|数字|日期|时间|上传|开关|滑块"
                           r"|input|select|textarea|radio|checkbox|date", re.I)


def _is_matrix_row(line: str) -> bool:
    """除首格之外全是打勾/横线 → 这是「功能清单表」，首格是操作名不是字段。

    为什么单列一条（2026-11-17 实测）：PRD 除字段表外还有一张「功能｜Web｜APP｜
    小程序」的功能清单表——

        | 失败重试 | √ | √ | √ |
        | 仓库解绑 | √ | — | — |

    它没有控件列也没有必填列，`_not_field_row` 的判据全落在空处；而整体为「是」
    的必填标记它又对得上 → 逐行产「【异常】失败重试-为空时提交被拦截」这种**对
    按钮清空再校验**的用例（-262 定版稿 45 条里 21 条出自这里，整批是废的）。
    判据只认格子形态、不认业务词：有控件词的行不算（字段表确有控件列写「√」）。
    """
    row = _cells(line)
    if len(row) < 3:
        return False                       # 两列的「| 字段 | 说明 |」不是清单表
    if any(_CTRL_CELL_RE.search(c) for c in row[1:]):
        return False
    return all(c.lower() in _CHECK_CELLS for c in row[1:])


def _required_in_cell(line: str) -> bool:
    """「是否必填」按列判（控件类型右边那一列），不看正文里的「必填」二字。

    表格行正文里出现「必填」往往是**别的字段**的说明（「模板字段：编号（必填）」），
    按正文判会把「模版下载」这种操作入口也标成必填字段。
    """
    row = _cells(line)
    return any(c.lower() in _REQUIRED_CELL for c in row[1:3])


def _not_field_row(line: str, name: str) -> bool:
    """这一行到底在不在描述一个**可录入/可校验的字段**。

    两条通用判据（都不认业务词）：
      ① 首列是文档结构标签（字段/功能说明/备注…）→ 讲的是结构不是字段；
      ② 四列以上的表格里，「控件类型」那一列既不是控件词也不是必填标记
         （写成「--」或一整句说明）→ 这行讲的是功能，不是字段。
    真实产物里这两类共造成 10 条假用例（「字段-为空时提交被拦截」「模版下载-为空
    时提交被拦截」「功能说明校验口径未定义」…），评审一眼就是机器乱写。
    """
    if re.sub(r"\s+", "", name or "") in _STRUCT_LABELS:
        return True
    # ③ 首格**有内容但只剩数字/符号** → 不是字段名，是表格被切碎的残片。
    # 实测（2026-11-05）：真实 PRD 抽出「6校验口径未定义」「2校验口径未定义」两条
    # 追问，产品根本答不了——那两行是「6位号 → 蓝色」这类说明句，首格只剩个数字。
    # 注意：**空首格**不能挡——「必填，长度不超过 20 个字符」这种没写字段名的行，
    # 正是要产「缺字段名」追问的合法信号（见 tests/test_pending_downgrade.py）。
    if (name or "").strip() and not re.sub(r"[\s\d\W_]+", "", name):
        return True
    # ④ 功能清单表的行（除首格外整行打勾）→ 首格是操作名，「清空它再提交」不成立。
    if _is_matrix_row(line):
        return True
    row = _cells(line)
    if len(row) < 2:
        return False                      # 冒号行/引号行没有列结构，交给文字判据
    has_col = (any(k in row[1].lower() for k in _CTRL_KWS)
               or any(c.lower() in _REQUIRED_CELL for c in row[1:3]))
    if has_col:
        return False                      # 有控件列或必填列 → 按字段处理
    # 没有控件列：只有「短约束」才可能是字段规格。整段功能说明（「模板字段校验 | --
    # | 用户上传模板后由后端校验字段：…」）是功能行，当成字段会产一条与原文无关的用例。
    return not _looks_like_field_rule(" ".join(row[1:]))


# 业务规则句的特征：长、带分号、多个逗号分句。字段约束行短且基本只有顿号逗号，
# 例如「必填，长度 5~20」「不超过 20 个字符。」（句号不算规则特征，约束行也常用）。
_RULE_MARKS = ("；", ";")


def _looks_like_field_rule(body: str) -> bool:
    """没字段名的这段文字，像不像「一条字段约束」（True 才值得报缺口）。

    反例（真实 PRD 里的规则正文，全部会落进「无字段名」分支）：
      「订单金额=商品小计-优惠券抵扣+运费；运费规则：订单满88元免运费」
      「接口异常时展示最近一次缓存快照，并标注「数据更新时间：…」」
    它们不是「缺字段名」，是被 `_split_name_body` 误当成规格的业务规则，
    报成待澄清只会制造噪音。
    """
    text = str(body or "").strip()
    if len(text) > 40 or any(m in text for m in _RULE_MARKS):
        return False
    return text.count("，") + text.count(",") <= 2
