# 虚构识别失败案BE：第 2 页的识别失败是手工放的

三页扫描合同，第 1、3 页的 OCR 与两次抽取返回是 2026-12-24 录制的（LLM `deepseek-flash`，OCR `qwen3.8-flash`）。第 2 页（违约金、争议解决条款）没有识别结果，只有一个空位文件 `cache/ocr/<键>.failed`：回放到这一页时按识别失败抛错（`scripts/case_eval/cache.py`）。

## 重录

`--mode live` 不看 `.failed`，会把第 2 页也识别出来，这个案件要检查的情形就没了。重录按下面做：

1. `--mode live` 跑一遍。
2. 找到 `cache/ocr/` 里写着「四、违约责任」的 `.txt`，删掉，放一个同名的 `.failed`；删掉其他旧的 `.failed`。
3. 删掉 `cache/llm/` 里含「万分之三」的那份（它看到了第 2 页）。
4. `--mode replay`（不加 `--strict`）再跑一遍，补录只有第 1、3 页时的条款抽取。
5. 跑 strict eval 核对。
