# 裁决：台账在 Mac 侧出，Windows 只交小数据包（2026-11-15 23:50）

> 面向 Mac 端接手 Agent。本文是 `docs/collab/REVIEW-20261115-win-to-mac.md`（行动清单定稿）的**数据分工补充**，
> 不改那份文档的结论与优先级：**P0 仍是 A1 定版 → A2 出台账 → A3 分诊 → A5 修不成立用例**。
> 拉取：`git fetch origin win-dev && git checkout origin/win-dev -- docs/collab/handoff-20261115/`

## 0. 结论：方向对，但「Windows 跑完发 markdown」不能当最终台账

Mac 的两条判断成立，照办：**不搬 29M 证据包**、**不覆盖 Mac 上更新的那批稿**。

但方案有个致命前提没解决：**Windows 侧只有 11/12~11/13 的旧稿**。上一轮已核实
`mac-dev` 与 `win-dev` 入库的 6 份 xlsx 完全相同，Mac 的 1115 稿 / 120 条稿只在 Mac 本地。
在 Windows 用旧稿跑出来的「44 项功能未覆盖 / 65 项维度缺口」，**对不上 Mac 的定版稿**——
拿它填台账，填完是另一份稿的台账，评审一问就穿。这正是行动清单 §7 A1「定版唯一真源」为什么排 P0。

**裁决**：Windows 交 **≈255 KB 小数据包**（菜单树 + 台账 + 页面文案 + 证据文件名索引）
→ **Mac 用自己的定版稿本地跑两条脚本 → Mac 出最终台账**。
Windows 那 4 份 `skeleton/` 只是**格式样例和交叉校验**，不是结论、不要照抄数字。

这样比「发 markdown」还省一轮来回：Mac 改稿后可以自己随时重跑，不用每次回头找 Windows。

---

## 1. 实测依赖（决定了根本不用搬数据）

| 用到的东西 | 谁依赖 | Windows 实际体量 | 处置 |
|---|---|---|---|
| 菜单树 `*_menu_tree.json` | `check_menu_coverage.py` 的**唯一**外部数据 | 3 份共 **2.7 KB** | 发 |
| 用例稿 xlsx | 两个脚本 | Mac 自己有更新的 | **不发、不覆盖** |
| 页面 HTML/PNG/弹窗快照 | 台账「依据」列只写**文件名引用** | 冷链 26M + 主靶 3.1M | **不搬**，只发文件名索引 24 KB |
| `pending_questions.json` | A3 分诊 | 冷链 293 条 / 主靶 243 条，190 KB | 发，**改名另存** |
| `page_texts.known_texts()` 页面实测文案 | 判「第②类索引断点」 | 89 / 56 条，4.6 KB | 发 |
| `audit_coverage.py` | **只读用例稿** | 0 | Mac 本来就能跑 |

代码链路已核：`check_menu_coverage.py` → `core/ui/menu_coverage.py` → `core/ui/menu_tree.paths()`，
只读 `data/kb/selectors/<项目>/*_menu_tree.json`，**完全不碰那 286 份证据**。
`audit_coverage.py` 只读 `data/projects/<项目>/cases/ui/*.xlsx`。
所以 Mac「19 份证据、没有菜单树」导致脚本跑不动，缺的其实只是 **2.7 KB 的菜单树**。

---

## 2. 数据包清单（已上传 `docs/collab/handoff-20261115/`）

| 目录 | 文件 | 大小 | Mac 侧处置 |
|---|---|---|---|
| — | `00-DECISION.md` | 本文 | 先读 |
| `menu-tree/冷链物流综合平台/` | `bsk_menu_tree.json`、`ego_menu_tree.json` | 2.2 KB | **拷到** `data/kb/selectors/冷链物流综合平台/`（Mac 没有菜单树，不覆盖） |
| `menu-tree/商用大数据/` | `bsk_menu_tree.json` | 0.5 KB | 拷到 `data/kb/selectors/商用大数据/` |
| `ledger/` | `pending_questions.WIN-20261115.cold.json`（293 全 open）、`...main.json`（243：234 open / 9 closed） | 190 KB | **只读，另存，禁止覆盖** Mac 的 `pending_questions.json` |
| `known-texts/` | `cold.json`（89 条）、`main.json`（56 条） | 4.6 KB | 分诊第②类时核对 |
| `evidence-index/` | `cold.json`（**286** 个文件名）、`main.json`（**15** 个） | 24 KB | 台账「依据」列引用 `file` 值 |
| `skeleton/` | `01-menu-coverage-cold.md`、`02-...main.md`、`03-audit-coverage-cold.md`、`04-...main.md` | 13 KB | **格式样例**；来自 Windows 11/12~11/13 旧稿，不是结论 |

**两条硬约束**：

1. **不写 `data/projects/*/cases/ui/`**，一个文件都不写。Mac 的稿是唯一真源。
2. 合并台账按 `norm_q`（问题文本归一）销号，**禁按 T 编号硬记**——两套编号不对齐，
   这是 `delivery_answers.py` 既有口径。Windows 台账只作为「补充候选」并入，不整体替换。

---

## 3. Mac 侧三步（最快，无需 Windows 再跑任何东西）

```bash
git fetch origin win-dev
git checkout origin/win-dev -- docs/collab/handoff-20261115/
H=docs/collab/handoff-20261115

# ① 只补菜单树（2.7 KB），不碰稿子
cp "$H/menu-tree/冷链物流综合平台/"*.json data/kb/selectors/冷链物流综合平台/
cp "$H/menu-tree/商用大数据/"*.json data/kb/selectors/商用大数据/

# ② 对着【定版稿】跑两条定点脚本（audit 本来就不依赖 Windows 数据）
PY=.venv/Scripts/python.exe
$PY scripts/check_menu_coverage.py "冷链物流综合平台" "<定版稿.xlsx>" --limit 60 > ledger/cold-menu.md
$PY scripts/audit_coverage.py --project "冷链物流综合平台" --cases "<定版稿.xlsx>" --out ledger/cold-ai.md
$PY scripts/check_menu_coverage.py "商用大数据" "<主靶定版稿.xlsx>" --limit 25 > ledger/main-menu.md
$PY scripts/audit_coverage.py --project "商用大数据" --cases "<主靶定版稿.xlsx>" --out ledger/main-ai.md

# ③ 按 §4 填四列台账；ledger/ 里的 Windows 台账只读，按 norm_q 并入
```

**交叉校验**：把 Mac 重跑结果与 `skeleton/01~04` 对一遍。数字不同是**正常的**（稿不同），
以 Mac 定版稿为准。**别为了对齐数字去改稿或改判据**——那会把口径又拧回旧稿。

---

## 4. 台账四列 + 三类分诊（沿用行动清单 §1，不再另行裁决）

四列固定：`未覆盖项 | 类型（功能/维度/口径） | 依据 | 处置`

- **依据列**：PRD 段落 / `evidence-index/*.json` 里的 `file` 值 / 「PRD 与页面皆无」三选一。
- **处置列**：`补用例` / `本次范围外·基线` / `待产品答复·编号` / `需带副作用侦察`。
- **三类分诊（A3）**：
  - ① **真缺信息** → 只有这类交产品；
  - ② **已采到但没接进判定层（索引断点）** → 改代码。判法：问题问的文案若出现在
    `known-texts/*.json` 里，就是②，不是采集缺口，别再跑真机侦察；
  - ③ **口径问题** → 改判据（例如把合成测试数据当编造、把 PRD 端点值当越界）。
- **登记过的遗漏 = 有理可查**，不是漏测事故。基线章节本次不设计合法，但必须写「本次范围外」。

---

## 5. 不做清单

- ❌ 不搬 26M 证据包、不重新侦察、不跑真机、不跑全量单测。
- ❌ 不覆盖 Mac 的 xlsx 与 `pending_questions.json`；不按编号硬合并两套台账。
- ❌ Windows 不产最终台账（稿不在这边）；不拿 `skeleton/` 的数字当结论。
- ❌ 不重新生成用例、不改 `core/`、不改阈值、不新增判据、不另立一套口径。

---

## 6. 安全边界（已核）

远端仓库 `private=true`。数据包**不含** `config/env_profile.json`（那份含 `base_url` /
明文 password）、不含截图与 HTML 内容、不含账号口令；台账字段只有
`id / question / ref / status / answer / src`，无 URL 与凭证键。
若仍认为业务追问原文不宜入仓：只取 `menu-tree/` + `known-texts/`（**7 KB**）即可跑通两条脚本，
台账另走私有通道。这是可选项，不阻塞。

---

## 7. 只需回一句

1. **定版稿文件名**（Windows 只要名字用于交叉校验，不需要拿稿子）。
2. 四列模板照行动清单 §1 执行 —— **不再裁决模板**，两边用同一份。

其余按行动清单 §7 的 P0（A1 定版 → A2 出台账 → A3 分诊 → A5 修不成立用例）推进即可。
