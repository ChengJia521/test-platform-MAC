"""弹窗字段规则抽取的离线契约测试（不连浏览器、不读项目快照，换项目照样跑）。

为什么单独成文件：这个模块决定「执行层按什么规则填值、造数层按什么上限造值」，
一旦判错，下游的报错全是「控件定位不到 / 填值未生效」，看着像用例写错，实际是
这里把类型判歪了。所以拿跨框架形态的最小样本把每条判据钉住。
"""
from __future__ import annotations

from core.ui.dialog_fields import field_rules, limits_for


def _one(html: str, name: str) -> dict:
    d = field_rules(html)
    hit = [f for f in d["fields"] if f["name"] == name]
    assert hit, "字段「%s」没抽到，实抽得 %s" % (name, [f["name"] for f in d["fields"]])
    return hit[0]


def test_text_with_required_maxlength_placeholder():
    html = """
    <div class="u-form-item is-required">
      <label class="u-form-item__label">手机号码</label>
      <div class="u-form-item__content">
        <input maxlength="11" placeholder="请输入手机号码">
      </div>
    </div>"""
    f = _one(html, "手机号码")
    assert f["type"] == "text"
    assert f["required"] is True
    assert f["maxlength"] == 11
    assert f["placeholder"] == "请输入手机号码"


def test_star_prefix_marks_required():
    """有的库不写 is-required，只在 label 前加星号。"""
    html = """
    <div class="el-form-item">
      <div class="el-form-item__label">* 车辆识别代号</div>
      <div class="el-form-item__content"><input maxlength="17"></div>
    </div>"""
    f = _one(html, "车辆识别代号")
    assert f["required"] is True
    assert f["maxlength"] == 17


def test_textarea():
    html = """
    <div class="ant-form-item">
      <label class="ant-form-item__label">备注</label>
      <div class="ant-form-item__content"><textarea placeholder="请输入内容"></textarea></div>
    </div>"""
    assert _one(html, "备注")["type"] == "textarea"


def test_radio_keeps_options_and_drops_field_name():
    """单选组：选项要抽到，且不能把字段名本身当成一个选项。"""
    html = """
    <div class="u-form-item">
      <div class="u-form-item__label">状态</div>
      <div class="u-form-item__content">
        <div role="radiogroup">
          <label><input type="radio" name="s"><span>正常</span></label>
          <label><input type="radio" name="s"><span>停用</span></label>
        </div>
      </div>
    </div>"""
    f = _one(html, "状态")
    assert f["type"] == "radio"
    assert f["options"] == ["正常", "停用"]


def test_select_by_combobox_role():
    html = """
    <div class="u-form-item">
      <div class="u-form-item__label">车辆类型</div>
      <div class="u-form-item__content">
        <div role="combobox"><input readonly class="u-select__input"></div>
      </div>
    </div>"""
    f = _one(html, "车辆类型")
    assert f["type"] == "select"
    # 下拉内部的搜索框天生 readonly，不能因此把整字段判成只读
    assert "readonly" not in f


def test_upload_with_size_and_formats():
    html = """
    <div class="u-form-item is-required">
      <div class="u-form-item__label">行驶证主页</div>
      <div class="u-form-item__content">
        <div class="u-upload"><input type="file"></div>
        <div class="u-form-item__tip">大小不超过 <b>5MB</b>，格式为 png/jpg</div>
      </div>
    </div>"""
    f = _one(html, "行驶证主页")
    assert f["type"] == "upload"
    assert f["required"] is True
    assert f["upload"]["size_mb"] == 5
    assert f["upload"]["formats"] == ["png", "jpg"]


def test_picker_when_placeholder_says_select():
    """「请选择」占位=弹层选值：值写不进去，必须点开弹层，判 text 会一直失败。"""
    html = """
    <div class="u-form-item">
      <div class="u-form-item__label">注册日期</div>
      <div class="u-form-item__content"><input placeholder="请选择注册日期"></div>
    </div>"""
    assert _one(html, "注册日期")["type"] == "picker"


def test_unknown_is_not_guessed():
    """富文本/自绘控件判 unknown —— 宁可报「需人工」，也不假装能填。"""
    html = """
    <div class="u-form-item">
      <div class="u-form-item__label">富文本说明</div>
      <div class="u-form-item__content"><div class="rich-editor" contenteditable="true"></div></div>
    </div>"""
    f = _one(html, "富文本说明")
    assert f["type"] == "unknown"
    assert "maxlength" not in f and "options" not in f


def test_native_select_options():
    html = """
    <div class="form-item">
      <label class="form-item__label">能源类型</label>
      <div class="form-item__content">
        <select><option>汽油</option><option>柴油</option></select>
      </div>
    </div>"""
    f = _one(html, "能源类型")
    assert f["options"] == ["汽油", "柴油"]


def test_duplicate_name_kept_once():
    """同一弹窗里同名字段只留一条：留着会让下游「按名查约束」取错值。"""
    html = """
    <div class="form-item"><label class="form-item__label">备注</label>
      <div class="form-item__content"><input maxlength="10"></div></div>
    <div class="form-item"><label class="form-item__label">备注</label>
      <div class="form-item__content"><input maxlength="99"></div></div>"""
    d = field_rules(html)
    names = [f["name"] for f in d["fields"]]
    assert names.count("备注") == 1
    assert limits_for([d], "备注")["maxlength"] == 10


def test_title_and_buttons():
    html = """
    <div class="u-dialog">
      <div class="u-dialog__header">新增用户</div>
      <div class="form-item"><label class="form-item__label">用户名</label>
        <div class="form-item__content"><input></div></div>
      <div class="u-dialog__footer"><button>取消</button><button>确定</button></div>
    </div>"""
    d = field_rules(html)
    assert d["title"] == "新增用户"
    assert "确定" in d["buttons"]


def test_empty_input_is_safe():
    """抽不到任何字段时返回空结构，不抛异常（调用方按「没采到」处理）。"""
    for bad in ("", None, "<div>没有表单</div>"):
        d = field_rules(bad)
        assert d["fields"] == []
