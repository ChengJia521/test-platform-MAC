"""取值/文案断言的辅助函数（从 locator_actions 拆出，单文件 ≤300 行约定）。

这里只放「怎么断」：取值断言要容忍页面截断/格式化（`to_have_value` 是精确比较），
文案断言要把候选一次等齐，未通过列表要按**两列**断（行号列 + 原因行）。
宽松命中（截断/前缀/包含）放行但打 `[expect-heal]` 复核警告——放宽匹配不许
静默通过（V3.2 expect_healer 纪律）。
拼进生成脚本后与动作 helper 同一个命名空间，函数间直接调用。
"""

ASSERT_HELPERS = '''
def _expect_value(page, label, value, kind: str = "text") -> None:
    """字段取值断言：容忍页面侧的截断与格式化，但**不允许空值蒙混**。

    真机证据：
      - 字段 maxlength 截断：输入超过上限的值，实际显示被截断的尾部；
      - 时间范围控件：输入「2026-05-25 08:00」显示「2026-05-25 08:00:00」。
    两者都不是产品缺陷，也不是断言该放水的地方——真值必须来自实际输入值。
    """
    box = _field(page, label, kind=kind)
    got = _shown_value(box, label)
    want = str(value or "").strip()
    flat_got = "".join(got.split())
    flat_want = "".join(want.split())
    if not flat_want:
        # 「默认为空」：空输入框，或自定义下拉还停在占位符/只剩字段名。
        if not flat_got or _only_label(got, label):
            return
        raise AssertionError("字段「%s」默认应为空，实际显示 %r" % (label, got))
    if not flat_got:
        raise AssertionError("字段「%s」没有显示值（期望 %s）" % (label, want))
    if flat_got == flat_want:
        return
    # 宽松命中（截断/前缀/包含）＝期望值被页面截断或格式化后的人工复核场景：
    # 放行但必须留痕（V3.2 expect_healer 纪律：放宽匹配不许静默通过），
    # 复核提示打进 pytest 输出，收尾归因（failure_taxonomy）能据此收敛。
    if (flat_got.startswith(flat_want) or flat_want.startswith(flat_got)
            or flat_want in flat_got):
        _healed = ("宽松匹配命中：期望 %r，实际 %r（可能为页面截断或格式化）——"
                   "建议人工复核该断言" % (want, got))
        print("[expect-heal] %s" % _healed)
        try:
            import allure as _allure
            _allure.attach(_healed, name="expect-heal",
                           attachment_type=_allure.attachment_type.TEXT)
        except Exception:                          # noqa: BLE001  无 allure 不拦断言
            pass
        return
    raise AssertionError("字段「%s」显示 %r，期望 %r（页面截断/格式化后仍不匹配）"
                         % (label, got, want))


def _expect_value_len(page, label, n) -> None:
    """字段取值**长度**断言：「「A」输入框显示 N 个字符」这类边界用例。

    边界用例只声明长度、不声明值，所以断取值长度而不是断具体值；空值/被截断
    同样不许蒙混（长度不等即失败，报实际长度与内容）。
    """
    box = _field(page, label)
    got = _shown_value(box, label)
    flat = "".join(str(got or "").split())
    if len(flat) == int(n):
        return
    raise AssertionError("字段「%s」取值长度应为 %s 个字符，实际 %s 个（%r）"
                         % (label, n, len(flat), got))


def _expect_any_text(page, *cands, wait: int = 12) -> None:
    """弱断言「结果区给出了反馈」：命中任一候选文案即通过（会等，默认 12 秒）。

    为什么需要：结果详情页的部分字段取值取决于**当天有没有数据**。
    查无数据时页面显示「暂无××数据」类文案——硬断具体字段值就是 100% 假失败，
    但这不是产品缺陷，也不是该删的断言。数据依赖类只验证
    「查询确实发起了、结果区有明确反馈」。

    必须轮询：点🔍 后结果区是异步渲染的，点完立刻读正文只能读到查询条件面板
    （真机第一次实跑就是这么挂的）。wait 秒数由装配期按「前面有没有异步动作」
    放宽（真机 test_82：串行查询 >30s，12s 等不到结果区渲染）。
    """
    want = [str(c) for c in cands if str(c or "").strip()]
    body = ""
    for _ in range(int(wait) * 2):                 # × 500ms
        try:
            body = " ".join(page.locator("body").inner_text(timeout=3000).split())
        except Exception:                          # noqa: BLE001
            body = ""
        for w in want:
            if w in body:
                return
        page.wait_for_timeout(500)
    pretty = "/".join(want[:-1]) + " 或 " + want[-1] if len(want) > 1 else "".join(want)
    raise AssertionError("结果区等 %s 秒仍没有 %s；页面文案：%s"
                         % (wait, pretty, body[:120]))


def _expect_not_empty(page, label) -> None:
    """弱断言「刚填过的字段非空」：输入框读 value，自定义下拉容器读文本。

    `not_to_have_value("")` 对 div 容器（seta-container）会报「not an input」，
    而这类弱断言挂的正好是自定义下拉字段——统一走这里，语义不变、容器也能断。
    """
    box = _field(page, label)
    got = _shown_value(box)
    if not "".join(got.split()) or "请选择" in got:
        raise AssertionError("字段「%s」仍为空（期望已填入）" % label)


# 文档措辞 → 产品文案。「同一件事的两种说法」映射，**不做模糊/包含推断**：
# 模糊匹配会把断言变成恒真。
# 内置默认为**空**（通用性红线：文档话术/产品文案是项目专属知识，不进代码）；
# 项目在 config/vocab_alias.json 声明 {"row_alias": {…}, "row_threshold": 文案}
# 叠加（core/ui/locator_assert.use 重建本模板）。
_ROW_ALIAS = __ROW_ALIAS_REPR__
_ROW_THRESHOLD = __ROW_THRESHOLD_REPR__


def _row_cands(reason) -> list:
    """一条「校验失败原因」的候选文案：文档原话 → 产品文案 → 两条通用补写规则。

    顺序即优先级：原话先试（文档与产品一致的场景零成本），再试别名。
    """
    r = str(reason or "").strip()
    out = [r] if r else []
    if r in _ROW_ALIAS:
        out.append(_ROW_ALIAS[r])
    if r.endswith("为空"):                          # 文档「开始时间为空」/页面「…不能为空」
        out.append(r[:-2] + "不能为空")
    if _ROW_THRESHOLD and "阈值" in r and not r.startswith("阈值"):
        out.append(_ROW_THRESHOLD)               # 阈值值域/整数性错，产品统一文案
    seen, uniq = set(), []
    for c in out:
        if c and c not in seen:
            seen.add(c)
            uniq.append(c)
    return uniq


def _expect_row(page, reason, row_no: int = 0, also: str = "") -> None:
    """「未通过列表第 N 行」按**两列**断言：行号列有数字 + 该原因的那一行存在。

    真机结构（探针取证）：未通过列表是标准表格，表头
    `行号 / 字段A / 字段B / (时间列) / 校验失败原因`，每个单元格独立。
    用例预期写的是「行号3」这种连句，`to_contain_text("行号3")`
    在页面上永远不成立（历史 run 的行级用例全挂在同一处）。

    定位口径**两级**（两次真机都踩过）：
    ① 不能用 `tbody tr`：校验行不在 tbody 里（tbody 只有日历表），按它取永远是 0 行；
    ② 也不能只在「含校验失败原因的 table」里面找：那张表只挂表头，数据行是
       旁边的 `role=row` 行（「实际行」只有表头一行）→ 范围放大到「数据校验」弹窗，
       行按 `tr` 或 `[role="row"]` 两种口径一起找，单元格按 `td` 或 `[role="cell"]`。

    row_no=0 表示**不锁具体行号**：行号真值由数据文件第几行决定（用例常与数据
    差一行），锁死等于把数据文件的形状焊进断言，换个模板就假失败。此时只断
    「行号列有数字」。
    """
    # 先轮询等「数据校验」弹窗把未通过列表渲染出来（点【开始校验】后是异步的）。
    # 不能「count==0 就退回 body」：body 永远可见，一退回就等于放弃等待，
    # 立刻读到还没渲染的页面正文并报「没有行号列」（run 20261029-202419 test_03
    # 截图里弹窗明明已经显示行号 2 / 开始时间不能为空，断言却在渲染前读完了）。
    scope = None
    for _ in range(30):                        # 30 × 500ms ≈ 15s
        cand = page.locator('div.u-dialog__body').filter(has_text="校验失败原因")
        try:
            if cand.count():
                scope = cand.first
                break
        except Exception:                      # noqa: BLE001
            pass
        page.wait_for_timeout(500)
    if scope is None:
        scope = page.locator("body")           # 非弹窗形态（独立页面）才退回整页
    expect(scope).to_be_visible(timeout=15000)
    head = " ".join(scope.inner_text(timeout=5000).split())
    if "行号" not in head or "校验失败原因" not in head:
        raise AssertionError("未通过列表没有「行号 / 校验失败原因」列；实际正文：%s"
                             % head[:160])
    cands = _row_cands(reason)
    rows = scope.locator('tr, [role="row"]')
    # 列表是**逐行异步渲染**的（真机 20261029-210009 test_65：截图里 6 行都在，
    # 断言读到的「实际行」只有 2 行 → 在读渲染中途就判了没命中）。等行数连续
    # 3 次采样不变（≈1s 稳定）再判，最多等 6s。
    _last, _stable = -1, 0
    for _ in range(20):
        try:
            _n = len(rows.all_inner_texts())
        except Exception:                  # noqa: BLE001  元素 detach 时重采
            _n = -1
        if _n > 0 and _n == _last:
            _stable += 1
            if _stable >= 3:
                break
        else:
            _stable = 0
            _last = _n if _n > 0 else _last
        page.wait_for_timeout(300)
    row = None
    for cand in cands:
        got = rows.filter(has_text=cand)
        if also:
            # 行内锚点（多值用 | 分隔，**每个都必须落在同一行**）：多条产品文案
            # 相同靠值区分；「该行行号为N、字段X显示某值」这类预期点名了行内其它
            # 列，锚点是「断的确实是那一行」的证据。锚点不命中就是失败 —— 不做
            # 「丢掉锚点再试一次」的退让，否则又回到只断原因的半假绿。
            for part in [p.strip() for p in str(also).split("|") if p.strip()]:
                got = got.filter(has_text=part)
        try:
            if got.count():
                row = got.first
                break
        except Exception:                      # noqa: BLE001
            continue
    if row is None:
        # 打「造数缺口」标：行断言是确定性的，缺这一行说明**当前绑定的数据文件没有
        # 覆盖该场景**（例如混合错误数据里没有「结束时间为空」这一行），
        # 不是产品缺陷。failure_taxonomy / 报告据此归到「数据」类而不是「产品缺陷」。
        raise AssertionError("【数据缺口】未通过列表里没有「%s」这一行（候选：%s%s）—— "
                            "当前数据文件未覆盖该场景，或产品文案与文档不一致；实际行：%s"
                            % (reason, " / ".join(cands),
                               "，值锚点 %s" % also if also else "",
                               " | ".join(rows.all_inner_texts())[:200]))
    expect(row).to_be_visible(timeout=5000)
    import re as _re
    cells = row.locator('td, [role="cell"]')
    try:
        has_cell = cells.count() > 0
    except Exception:                          # noqa: BLE001
        has_cell = False
    if not has_cell:                           # 纯 div 行：整行文本以行号开头
        expect(row).to_have_text(_re.compile(str(row_no) if row_no else r"\\d+"))
        return
    expect(cells.first).to_have_text(
        _re.compile(str(row_no) if row_no else r"^\\d+$"))


'''

# 内置默认（模板里的 __*_REPR__ 占位符由 _build_helpers 注入；外置叠加见 use）。
_ROW_ALIAS_DEFAULT: dict = {}
_ROW_THRESHOLD_DEFAULT = ""
_ROW_ALIAS: dict = dict(_ROW_ALIAS_DEFAULT)
_ROW_THRESHOLD: str = _ROW_THRESHOLD_DEFAULT


_TMPL = ASSERT_HELPERS          # 原始模板快照（含占位符）——重建永远从它出发


def _build_helpers() -> str:
    return (_TMPL
            .replace("__ROW_ALIAS_REPR__", repr(_ROW_ALIAS))
            .replace("__ROW_THRESHOLD_REPR__", repr(_ROW_THRESHOLD)))


# 导入期按内置默认构建一次（无叠加 = 与历史版本逐字节一致）。
ASSERT_HELPERS = _build_helpers()


def use(project: str = "") -> None:
    """重载别名表：内置默认 ⊕ config/vocab_alias.json，重建注入模板。

    use("")（或项目无配置）= 内置默认原样，生成脚本与历史版本逐字节一致。
    叠加语义：同名键**覆盖**（别名是「同一件事的两种说法」的真值映射，项目
    侧声明即权威——追加会造成一文多义，模糊匹配的口子不能开）。
    """
    global ASSERT_HELPERS, _ROW_ALIAS, _ROW_THRESHOLD
    try:
        from core import project_config as _pc
        from core import registry_schema as _rs
        ov = _pc.load(project, "vocab_alias.json", None, cache=False) or {}
        errs = _rs.validate_vocab("alias", ov)
        if errs:
            import warnings
            warnings.warn("vocab_alias.json 有 %d 处不合规（首位：%s），"
                          "按空叠加处理" % (len(errs), errs[0]))
            ov = {}
    except Exception:                          # noqa: BLE001
        ov = {}
    merged = dict(_ROW_ALIAS_DEFAULT)
    for k, v in (ov.get("row_alias") or {}).items():
        if str(k).strip() and str(v).strip():
            merged[str(k).strip()] = str(v).strip()
    _ROW_ALIAS = merged
    _ROW_THRESHOLD = str(ov.get("row_threshold") or "").strip() \
        or _ROW_THRESHOLD_DEFAULT
    ASSERT_HELPERS = _build_helpers()


__all__ = ["ASSERT_HELPERS", "use"]
