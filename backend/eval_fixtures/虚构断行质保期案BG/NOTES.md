# 虚构断行质保期案BG：人为改过的 LLM 缓存

本案的 LLM 缓存（`cache/llm/` 下唯一的那份抽取返回）是 2026-12-24 真实录制的，但录制时模型自己把断行接成了「24个月」。为了守住「模型照抄断行时不能只读后一段」（#407），录制后把 `warranty_period`、`retention_clause_text`、`payment_clause_text` 三个取值里的「24个月」改成合同原文的写法：`2` 换行 `4个月`。其余返回没有改。

用 `--mode live` 重录会覆盖这处改动，本案就不再守 #407。重录后按上面三个字段改回断行写法，再跑 strict eval 核对与 `expected.json` / `baseline.json` 一致。
