"""UI 步骤白名单句式（core/ui/step_vocabulary）。

白名单的价值在于「可枚举、可校验」：词表之外的写法翻译器翻不出定位器，
只会在脚本里留 TODO。所以这里把「合格句式」与四类不合格（多动作/缺对象/
不在白名单/不可判定）逐条钉住，改动词表时会立刻暴露。
"""

from core.ui import step_vocabulary as vocab

CODE = lambda step: [i["code"] for i in vocab.check_step(step)]  # noqa: E731


# --------------------------------------------------------------- 合格句式
def test_single_action_sentences_pass():
    for step in ("点击【查询】", "点击🔍", "上传「批量实时位置查询模板」",
                 "输入「车牌号」「云F07017D」", "在「备注」输入框输入「abc」",
                 "切换至「历史轨迹」table标签", "查看「停车时长阈值（分钟）」的取值",
                 "刷新页面", "返回查询条件", "选择「车牌颜色」为蓝色",
                 "清空「车牌号」", "导出实时定位信息csv"):
        assert CODE(step) == [], f"合格句式被误判：{step} → {CODE(step)}"


def test_leading_modifier_is_not_a_second_action():
    """「连续点击」测的是幂等，仍是一个动作。"""
    assert CODE("连续点击【提交】") == []
    assert CODE("再次点击【查询】") == []


def test_step_number_is_stripped_before_matching():
    assert CODE("1、点击【查询】") == []
    assert vocab.clean_step(" 2. 点击【提交】。") == "点击【提交】"


# --------------------------------------------------------------- 四类不合格
def test_two_actions_in_one_sentence_are_flagged():
    got = vocab.check_step("点击菜单「车辆查询」，进入车辆查询页面")
    assert [i["code"] for i in got] == ["VOCAB_MULTI"]
    # 分句各带动词的提示是「分句动作」（链式翻译能逐句翻，只是要拆句）
    assert "动作" in got[0]["detail"]

    got = vocab.check_step("输入「车牌号」「京A」并选择「车牌颜色」为蓝色")
    assert [i["code"] for i in got] == ["VOCAB_MULTI"]


def test_action_without_object_is_no_object_not_unmapped():
    """「输入云F07017D」有动作没对象：不知道往哪个框输入，要给出补对象的提示。"""
    got = vocab.check_step("输入云F07017D")
    assert [i["code"] for i in got] == ["VOCAB_NO_OBJECT"]
    assert "缺少可定位的操作对象" in got[0]["detail"]


def test_sentence_outside_vocabulary_is_unmapped():
    assert CODE("页面展示查询结果") == ["VOCAB_UNMAPPED"]


def test_vague_description_is_flagged():
    got = vocab.check_step("系统应正常工作")
    codes = [i["code"] for i in got]
    assert "VOCAB_VAGUE" in codes


def test_env_wait_step_goes_to_precondition():
    got = vocab.check_step("等待登录会话过期")
    assert [i["code"] for i in got] == ["VOCAB_ENV"]
    assert "前置条件" in got[0]["detail"]


# --------------------------------------------------------------- 用例级
def test_case_ratio_counts_clean_steps_only():
    case = {"测试步骤": "1、点击【查询】\n2、输入云F07017D\n3、查看「结果」"}
    res = vocab.check_case(case)
    assert res["total"] == 3
    assert res["mapped"] == 2
    assert res["ratio"] == 0.667
    assert res["issues"][0]["step"] == 2


def test_case_without_steps_has_zero_ratio():
    assert vocab.mapped_ratio({"测试步骤": ""}) == 0.0


def test_suggest_gives_actionable_rewrite():
    assert "拆句" in vocab.suggest("点击菜单「车辆查询」，进入车辆查询页面")
    assert "补对象" in vocab.suggest("输入云F07017D")
    assert "改句式" in vocab.suggest("页面展示查询结果")
    assert vocab.suggest("点击【查询】") == ""


def test_iter_issues_carries_case_title():
    rows = vocab.iter_issues([{"用例标题": "【异常】输入车牌号",
                              "测试步骤": "1、输入云F07017D"}])
    assert rows and rows[0]["title"] == "【异常】输入车牌号"
    assert rows[0]["code"] == "VOCAB_NO_OBJECT"


def test_step_vague_words_are_covered_by_expectation_side():
    """B-2：步骤侧模糊词必须全部被预期侧词表（quality_check.VAGUE_WORDS）覆盖。

    两侧不同步时，模型会把「功能正常」这类模糊描述从步骤挪进预期绕闸。
    """
    from core.generator.quality_check import VAGUE_WORDS

    for word in ("正常显示", "合理展示", "适当", "流畅", "正常工作", "界面正常",
                 "功能正常", "友好提示", "符合预期", "表现正常", "无明显异常"):
        assert word in VAGUE_WORDS, f"预期侧缺模糊词「{word}」"
