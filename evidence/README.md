# evidence/ — 跨机器可复核证据

两台机器各有一个 AI 在改这个平台。`data/` 下的运行时资产（侦察表、质量账本、
选择器表、页面快照）**不入库**，所以两边看到的数据天然不同步。结论只能靠这里
的小报告传：拉的人是拿证据复核，不是指望数据一致。

## 什么进这里

| 文件 | 内容 | 来源 |
|---|---|---|
| `manifest.json` | commit、输入文件、各文件哈希、8 维结论 | 采集时生成 |
| `quality.json` / `quality.txt` | 基准台：人工基线 vs 平台产物逐项对照 | `case_quality_bench.py --json` |
| `audit8.json` / `audit8.txt` | 8 维交付审计（A 可溯源…H 缺陷可捕获） | `core/generator/audit8.py` |
| `generality.json` | 双域通用性（电商订单 / 支付交易） | `logs/generality_report.json` |
| `summary.md` | 一页人读结论 + 复现命令 | 采集时生成 |

## 什么不进这里

截图、DOM 快照、har、allure 结果、原始需求 docx、用例 xlsx 本体、任何带内网
地址或账号的东西。这些留在各自机器的 `data/` 里，只把**结论和数字**搬过来。

## 生成

```bash
python scripts/collect_evidence.py --project <项目> --cases <xlsx> \
    --requirement <平台口径需求.md> --tag <标记>
```

`--requirement` 用**需求全文**：生成时按变更段裁剪是对的，核对事实时必须能查
到基线里明写的数值，否则会把真需求判成编造。平台口径的双文档用
`scripts/prepare_dual_doc.py` 生成，别手写 md。

## 守门

`tests/test_evidence_hygiene.py` 在 pytest 里检查：每份证据必须有 manifest、
单文件 <256KB、不含内网地址/明文密钥。脱敏规则就是 `collect_evidence.scrub`。
