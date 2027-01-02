# 虚构两份都有付款案BZ：人为改过的 LLM 缓存

本案的两份 LLM 缓存都是 2027-01-02 真实录制的。录制初次抽取（字段较多的那份）时，模型自己就把付款、违约条款取成了主合同的，体现不出「取成战略合同的」（#285），所以录制后把下面七项改成照抄战略合同、出处写《泰州虚构集团电梯采购战略合同.pdf》：

- `payment_clause_location`、`payment_clause_text`、`payment_clause_summary`：第三条 3.1 至 3.3（20%、70%、100%）；
- `breach_interest_clause_location`、`breach_interest_rate_text`、`breach_clause_text`：第七条，每日万分之一；
- `warranty_period`：第六条，24个月（录制时为空；主合同没写质保期，用来核对放回战略合同的值）。

另一份是改过之后，系统从主合同重新读条款的那次调用，没有改。

用 `--mode live` 重录会覆盖这些改动，本案就不再守 #285。重录后按上面七项改回，再跑 strict eval 核对与 `expected.json` / `baseline.json` 一致。
