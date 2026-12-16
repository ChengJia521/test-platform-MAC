# 测试点评审页人工操作指引（2026-12-16）

## 1. 打开页面

在仓库根启动平台（端口按需替换）：

```bash
cd test-platform
PYTHONPATH=. .venv/bin/python web/server2.py 8932
```

- 业务项目：`http://127.0.0.1:8932/cases/review?project=<项目名>`
- 验收夹具项目（当前 36 个未用元素所在）：
  ```bash
  TEST_PLATFORM_PROJECTS_DIR="$PWD/data/eval/gen_upgrade/projects" \
  PYTHONPATH=. .venv/bin/python web/server2.py 8932
  ```
  打开 `http://127.0.0.1:8932/cases/review?project=_eval_gen_upgrade`。

## 2. 改 / 删 / 增 → diff → 冻结

1. 在「测试点清单」中直接改某行字段；删除某点用该行删除按钮/操作；在下方表单新增测试点（ID/维度/角色/前置/动作/预期要点/出处）。
2. 点「保存评审修改」——页面顶部出现与已冻结契约的差异：新增 / 删除 / 修改 / 未变 数量。
3. 核对 diff 无误后点「**冻结为生成契约**」。冻结会按测试点 ID 幂等回流 `golden_cases`（在线金标 `kind=contract_ref`，是契约参考不是可执行用例）。
4. 需要留痕时保存冻结前后的 `state` JSON 与页面 HTML；重新跑 `scripts/enum_ab_check.py` 会自动读取该 state，不需要 `--simulate-review`。

## 3. 未用 PRD 元素三态处置

页面下方「未用 PRD 元素清单」每条记录提供三种处置，保存后 `trace` 统计与「未处置数」同步更新：

- **补测试点**：只在确有 PRD 依据时新增/补充对应测试点，禁止为消清单臆造测试点。
- **不适用**：必须填写理由（文本不能为空）。
- **待确认**：保留给产品/评审确认，仍计入未处置数。

当前验收夹具基线：107 个 PRD 元素、已用 71、未用 36、已处置 0、未处置 36（证据：`data/eval/gen_upgrade/enum_ab/trace.json`）。人工完成后把冻结前后的 state/HTML 归档，并重跑 `trace.py` / `enum_ab_check.py` 核对未处置数真实下降。
