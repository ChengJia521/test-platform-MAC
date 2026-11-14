# 交接：用例质量治理（2026-11-14）

## 用户目标（原话口径，不许替换成别的指标）

> 用例质量是最重要的：尽量少漏测、经得起评审、可以直接拿来测试用。

流程要求：按平台自身顺序走「上传 PRD → 选择章节 → 生成用例」，然后评估质量，
与 WorkBuddy 对比稿比对。质量确认 OK 之后才进 UI 自动化。

## 已完成（提交链）

```
c530137  fix(fact_observed): 只核「」引用，不在中文里猜裸词边界
3437115  [approved] 实测口径核对 + 共享层词表结构闸
cbeebb5  fix(fact_observed): 候选排序跨进程不稳定 + 澄清候选不是自动结论
b168fa2  [approved] 修3：环境侦察按菜单名定向补采（menu_hints）
43e4814  [approved] 修2(A)：分档长度上限行转待澄清
3901235  [approved] 修1：跨块合并补同标题去重收口层
efefd6c  feat(cases): 纯章节生成接 compose
```

- **修1 跨块去重** `core/generator/case_dedup.py`：只做归一标题精确匹配，宁留不删。
- **修2(A) 分档上限**：`field_spec._multi_tier_max` 识别「个人 ≤100；非个人 ≤30」
  这类一行多档，整行转 T-xx 待澄清，不再抽单值造矛盾用例。
- **修3 侦察定向** `core/ui/recon.py` + `web/case_env_views.py`：`menu_hints` 参数。
- **实测口径核对** `core/generator/fact_observed.py`：PRD 写 A 名、实测叫 B 名时，
  标【待确认】+ 备注列同页候选。三态 hit/miss/none，none 不动。
- **结构闸** `tests/test_no_new_hardcoded_vocab.py` + `config/vocab_budget.json`：
  AST 数中文字面量表，只许减不许增（core 328 / web 10）。
- **用户级铁律** `~/.dsh/AGENTS.md` 新增「通用性铁律」四条。
- **Skill** `~/.dsh/skills/generic-code-guard/SKILL.md`。

## 待修复（按优先级）

### 1. 侦察采不到目标页，修3 实质未生效（最影响质量）
`menu_hints` 只在**已扫页的菜单列表**里排序。冷链登录后落在冷库资源页，
其侧边栏没有指向社会主体管理的可用链接，所以引不出来。
实测证据：`page_fields({"page":"社会主体"}) → available: ["/resourceVisual/coldStorageResource"], count: 0`。

**用户已选定方案**：按 PRD 菜单路径逐级点进去（4.8.2 写了
「平台运营管理 → 用户与权限管理 → 社会主体管理」），而不是等 DOM 发现。
**尚未写代码。**

### 2. 口径矛盾只收窄未消除
新稿 120 条里仍有 3 行「未标类型却用 100/101 卡主体名称」，`31_HITS` 7→9。

### 3. 模糊重复变体变多
`主体名称输入100字符查询` 从 1 条变 4 条不同措辞。精确去重测不出，
语义合并需人工或模型判断。建议交审核页，不做机器静默合并。

### 4. 核对覆盖率低
`fact_observed` 只核「」引用，120 条里只核到 4 条（28 处错名只捕获 5 处）。
根因：模型写标题时常不加「」。**正确方向是生成期规范模型给控件名加「」**，
不是让核对层猜裸词（三次试错证明猜必误伤）。

### 5. 近似候选分不出真名
`_near` 按字面重合度，`下载中心`/`导出中心`/`个人中心` 得分相同。
真要给答案得上语义手段（词向量/模型），量级不同，未做。

## 关键资产位置

- 用例产物：`data/projects/冷链物流综合平台/cases/ui/`
  - `...-20261114-6.xlsx` 修1/2/3 后重跑（120 条）
  - `...-20261114-6-实测核对.xlsx` 副本，9 处标注（原文件未动）
  - `...-20261114-5.xlsx` 修复前（119 条）
- 章节库：`data/kb/prd_baseline_chapters/冷链物流综合平台.json`（425 章）
- 快照：`data/kb/selectors/冷链物流综合平台/`（**只有冷库资源页**，缺目标页）
- 项目配置：`data/projects/冷链物流综合平台/config/observed_names.json`
- 对比稿：`/Users/macbook/Downloads/【冷链物流综合服务】测试用例-PRD-V1.1.xlsx`
- PRD：`/Users/macbook/Documents/测试项目/冷链物流综合平台/需求文档/中数联-冷链物流综合平台-PRD-V1-20261105.docx`

## 环境

- 平台服务：`cd test-platform && ./.venv/bin/python web/server2.py 8932`
- 测试环境：`https://zsl-dev.e6gpshk.com/login?redirect=/index`，admin/admin123
- 三件套验证：
  ```bash
  env -u PYTHONPATH ./.venv/bin/python -m pytest tests/ -q -p no:randomly
  ./.venv/bin/python scripts/verify_generality.py
  ```
  当前基线：`2284 passed, 2 skipped`；双域闸 exit 0、审计违规 0。

## 踩过的坑（详细见 skill `generic-code-guard`）

1. **黑名单闸拦不住新词表** —— 在 core 写死「中心/列表/看板」后缀表，
   business_words 只查已登记 10 个词，全绿放行，被用户当场抓到。
2. **兜底值同样是预设** —— 删了项目词表却留 8 个「中性后缀」当兜底，
   用户指出「兜底等于替所有项目预设命名习惯」。改为没配置不判断。
3. **注释举例也会踩雷** —— docstring 写真实项目名，闸直接红。
4. **中文无词边界，别在标题里猜裸词** —— 切出过「体列表」碎片，
   也把「查询主体列表」当名字。三次试错后只核「」引用。
5. **排序必须完全确定** —— 同分时交给 set 迭代顺序，跨进程因哈希随机化
   变序，同一输入给出两种结论。末位用字典序兜底。
6. **别自己夸能力** —— 曾说「候选第一位就是真名」，实测三个候选同分，
   字面匹配根本分不出来。已改为「需人工判断，非自动结论」。

## 下一步建议

按用户优先级：先做「待修复 1」（按 PRD 菜单路径点），因为它让整条
「侦察→实测事实→用例措辞」链路真正闭合；其余 2-5 属于打磨，
且 4 的正确解法在生成期而非核对期。
