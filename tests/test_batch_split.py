"""batch_split：章节切块的通用性与完整性锁（分批生成防 504 的入口）。"""

from core.generator.batch_split import split_requirement


def _norm_lines(text: str) -> list[str]:
    return [ln.strip() for ln in (text or "").splitlines() if ln.strip()]


def test_empty_returns_empty():
    assert split_requirement("") == []
    assert split_requirement("   \n  \n") == []
    assert split_requirement(None) == []  # type: ignore[arg-type]


def test_single_block_when_no_subtitles():
    req = "功能说明：用户可新增、编辑与删除基础数据记录。\n\n字段：编号、名称、状态。"
    chunks = split_requirement(req)
    assert len(chunks) == 1
    assert _norm_lines(chunks[0]) == _norm_lines(req)


def test_subtitle_split_keeps_every_line():
    req = "\n".join([
        "5.1.5 航空基础数据",
        "本章节定义航空基础数据的录入与维护。",
        "5.1.5.1 机型档案管理",
        "机型档案：新增、编辑、删除、导入导出。",
        "字段：机型编号、机型名称、座位数、最大航程。",
        "5.1.5.2 航线网络维护",
        "航线网络：按航线编号维护起降机场、班期。",
        "字段：航线编号、起飞机场、降落机场、班期。",
    ])
    chunks = split_requirement(req)
    assert len(chunks) == 2
    # 每块自含小标题
    assert "5.1.5.1 机型档案管理" in chunks[0]
    assert "5.1.5.2 航线网络维护" in chunks[1]
    # 合并后不丢任何正文行（顺序等价）
    assert _norm_lines("\n".join(chunks)) == _norm_lines(req)


def test_preamble_joins_first_block():
    req = "\n".join([
        "概述：航空基础数据是运行的核心主数据。",
        "5.1.5.1 机型档案管理",
        "机型档案：新增、编辑、删除。",
        "5.1.5.2 航线网络维护",
        "航线网络：维护起降机场、班期。",
    ])
    chunks = split_requirement(req)
    assert len(chunks) == 2
    assert "概述：航空基础数据是运行的核心主数据。" in chunks[0]
    assert "5.1.5.2 航线网络维护" in chunks[1]


def test_char_limit_splits_paragraphs_without_losing_rows():
    long_par = "\n".join("第%d行：这是一个用于验证超长切分不丢行的测试段落。" % i
                         for i in range(80))  # 80 行 > 1200 字符
    chunks = split_requirement(long_par, char_limit=1200)
    assert len(chunks) >= 2
    assert max(len(c) for c in chunks) <= 1200 + 40  # 单行最多超一点
    assert _norm_lines("\n".join(chunks)) == _norm_lines(long_par)


def test_subtitle_blocks_under_char_limit_still_subtitle_split():
    # 小标题足够多（>1）时优先按小标题切，即使总长没超上限
    req = "\n".join([
        "1.1 功能一", "功能一的说明。",
        "1.2 功能二", "功能二的说明。",
    ])
    chunks = split_requirement(req)
    assert len(chunks) == 2
    assert chunks[0].startswith("1.1 功能一")
    assert chunks[1].startswith("1.2 功能二")


def test_unit_limit_keeps_whole_function_in_one_block():
    """4500 字内的功能单元必须一整块送出（2026-12-01 实测 3871 字 67s 无 504）。"""
    from core.generator.batch_split import split_units

    def _unit(n_children: int) -> str:
        lines = ["4.1 示例功能"]
        for i in range(1, n_children + 1):
            lines += [f"4.1.{i} 子节{i}", "字段" * 200]  # 每子节 ~400 字
        return "\n".join(lines)

    small = split_units(_unit(9), char_limit=4500)   # ~3600 字 → 1 块
    assert len(small) == 1, small
    assert small[0]["unit"] == "示例功能", small

    big = split_units(_unit(20), char_limit=4500)    # ~8000 字 → 2 块，单元名不丢
    assert 2 <= len(big) <= 3, big
    assert {c["unit"] for c in big} == {"示例功能"}, big
    assert [c["part"] for c in big] == list(range(1, len(big) + 1)), big
