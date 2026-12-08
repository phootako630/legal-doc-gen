# eval 的 LLM 输入长度统计（case_eval/context_length.py）与线上运行日志的输入 token 分布
# （scripts/prompt_length_report.py）：只出长度、计数、字段 key 与打分，不出原文与取值（材料均为虚构）。
import asyncio
import json
import subprocess
import sys
from pathlib import Path

import pytest

from app.agent import nodes as nodes_mod
from app.services import run_log
from app.services.extraction import build_combined_text
from app.services.prompt_loader import load_prompt
from scripts.case_eval import context_length as cl
from scripts.case_eval.cache import ReplayCache
from scripts.case_eval.runner import run_case
from scripts.case_eval.scoring import CORRECT, MISSING, PENDING, WRONG
from scripts.prompt_length_report import (
    estimate_from_counts,
    estimate_verdict,
    percentile,
    render,
    render_calibration,
    summarize,
    summarize_calibration,
)
from tests.test_case_eval import _fake_chat, _make_case

_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "prompt_length_report.py"


# ── 单次调用的长度 ────────────────────────────────────────────────────────────
def test_estimate_tokens_weights_chinese_heavier():
    assert cl.estimate_tokens("") == 0
    assert cl.estimate_tokens("合同总价") == 2  # 4 × 0.6 = 2.4
    assert cl.estimate_tokens("abcdefghij") == 3  # 10 × 0.3
    # 全角数字、中文标点按中文算：第条，１００元 7 个 × 0.6 + 半角「3」0.3 = 4.5
    assert cl.estimate_tokens("第3条，１００元") == round(7 * 0.6 + 1 * 0.3)


def test_measure_extract_call_counts_files_not_template_mark():
    files = [
        {"filename": "审批表.pdf", "identified_type": "审批表", "is_scanned": False, "text": "合同号 XX0001"},
        {"filename": "合同.pdf", "identified_type": "合同", "is_scanned": True, "text": ""},
    ]
    prompt = load_prompt("prompt-a-extract.md", {"files_text": build_combined_text(files)})
    rec = cl.measure_call([{"role": "user", "content": prompt}], "extract",
                          run_log.current_prompt(), True)
    # 模板说明里自带一个「【文件：...】」，要扣掉，只数拼进去的两份材料
    assert rec["files"] == 2 and rec["pages"] == 0
    assert rec["node"] == "extract" and rec["prompt"] == "prompt-a-extract.md"
    assert rec["chars"] == len(prompt) and rec["est_tokens"] == cl.estimate_tokens(prompt)


def test_measure_clause_call_counts_pages_and_keeps_no_text():
    pages = "\n\n".join(f"【第{n}页】\n第{n}条 甲方应于验收合格后付款" for n in (2, 3, 7))
    prompt = load_prompt("prompt-a-clauses.md", {"contract_filename": "某某合同.pdf", "contract_text": pages})
    rec = cl.measure_call([{"role": "user", "content": prompt}], "ocr_augment", run_log.current_prompt(), True)
    assert rec["pages"] == 3 and rec["files"] == 0 and rec["prompt"] == "prompt-a-clauses.md"
    dumped = json.dumps(rec, ensure_ascii=False)
    assert "某某合同" not in dumped and "验收合格" not in dumped


def test_wrap_chat_records_every_call_with_node_and_prompt(tmp_path):
    async def real(messages, json_mode=False):
        return {"ok": 1}

    async def in_node():
        token = run_log._node.set("extract")
        try:
            content = load_prompt("prompt-a-clauses.md", {"contract_text": "【第1页】\n虚构正文"})
            await cache.wrap_chat(real)([{"role": "user", "content": content}], json_mode=True)
            await cache.wrap_chat(real)([{"role": "user", "content": content}], json_mode=True)  # 命中缓存也记
        finally:
            run_log._node.reset(token)

    cache = ReplayCache(str(tmp_path), mode="replay")
    asyncio.run(in_node())
    assert cache.stats.llm_calls == 1 and cache.stats.llm_hits == 1
    assert [(c["node"], c["prompt"], c["pages"]) for c in cache.calls] == [
        ("extract", "prompt-a-clauses.md", 1), ("extract", "prompt-a-clauses.md", 1)
    ]


# ── 与打分关联 ────────────────────────────────────────────────────────────────
def _call(prompt, tokens, pages=0, files=0):
    return {"node": "n", "prompt": prompt, "chars": tokens * 2, "est_tokens": tokens,
            "files": files, "pages": pages, "json_mode": True}


def _r(key, verdict):
    return {"key": key, "verdict": verdict, "expected": "标准值保密", "actual": "系统值保密"}


_RESULTS = [
    _r("contract_no", CORRECT),
    _r("total_amount", WRONG),
    _r("defendant_name", MISSING),
    _r("court_district", PENDING),  # 待定不计
    _r("jurisdiction_text", WRONG),  # 规则推导（不在抽取提示词输出里）不计
    _r("payment_clause_text", CORRECT),
    _r("dispute_clause_location", WRONG),
]


def test_case_groups_with_clause_calls_uses_longest_clause_call():
    calls = [_call(cl.EXTRACT_PROMPT, 3000, files=4), _call(cl.CLAUSES_PROMPT, 1500, pages=5),
             _call(cl.CLAUSES_PROMPT, 9000, pages=40)]
    groups = cl.case_groups(calls, _RESULTS)
    assert set(groups) == {cl.GROUP_EXTRACT, cl.GROUP_CLAUSES}
    ext, cla = groups[cl.GROUP_EXTRACT], groups[cl.GROUP_CLAUSES]
    assert (ext[CORRECT], ext[WRONG], ext[MISSING]) == (1, 1, 1)
    assert ext["wrong_keys"] == ["total_amount"] and ext["missing_keys"] == ["defendant_name"]
    assert (ext["est_tokens"], ext["files"], ext["calls"]) == (3000, 4, 1)
    assert (cla[CORRECT], cla[WRONG], cla["est_tokens"], cla["pages"], cla["calls"]) == (1, 1, 9000, 40, 2)


def test_case_groups_without_clause_call_attributes_clauses_to_extract():
    groups = cl.case_groups([_call(cl.EXTRACT_PROMPT, 3000)], _RESULTS)
    assert set(groups) == {cl.GROUP_EXTRACT, cl.GROUP_CLAUSES_VIA_EXTRACT}
    assert groups[cl.GROUP_CLAUSES_VIA_EXTRACT]["est_tokens"] == 3000
    assert cl.case_groups([], _RESULTS) == {}  # 没有调用（如案件出错）就没有组


@pytest.mark.parametrize("tokens, label", [
    (0, "<4k"), (3999, "<4k"), (4000, "4k–8k"), (20000, "16k–32k"), (64000, "≥64k"), (200000, "≥64k"),
])
def test_bucket_label(tokens, label):
    assert cl.bucket_label(tokens) == label


def _case(name, calls):
    return {"case": name, "llm_inputs": calls, "context_length": cl.case_groups(calls, _RESULTS),
            "results": _RESULTS}


def test_cross_case_summary_and_section_are_value_free():
    cases = [
        _case("虚构甲", [_call(cl.EXTRACT_PROMPT, 3000), _call(cl.CLAUSES_PROMPT, 2000, pages=5)]),
        _case("虚构乙", [_call(cl.EXTRACT_PROMPT, 5000), _call(cl.CLAUSES_PROMPT, 20000, pages=60)]),
    ]
    rows = {(r["group"], r["bucket"]): r for r in cl.by_length(cases)}
    assert rows[(cl.GROUP_CLAUSES, "<4k")]["cases"] == 1
    assert rows[(cl.GROUP_CLAUSES, "16k–32k")][WRONG] == 1
    assert rows[(cl.GROUP_EXTRACT, "4k–8k")]["accuracy"] == pytest.approx(1 / 3)
    prompts = {r["prompt"]: r for r in cl.by_prompt(cases)}
    assert prompts[cl.CLAUSES_PROMPT]["max_pages"] == 60 and prompts[cl.CLAUSES_PROMPT]["count"] == 2
    text = "\n".join(cl.render_section(cases))
    assert "## LLM 输入长度与准确率" in text and "`total_amount`（错）" in text and "16k–32k" in text
    assert "保密" not in text  # 不出标准值、系统值
    assert "保密" not in json.dumps(cl.summary(cases), ensure_ascii=False)


def test_run_case_records_lengths_without_material_text(tmp_path, monkeypatch):
    case = _make_case(str(tmp_path))
    monkeypatch.setattr(nodes_mod, "chat", _fake_chat)
    result = asyncio.run(run_case(case, mode="replay"))
    assert result["error"] is None, result["error"]
    assert [(c["node"], c["prompt"], c["files"]) for c in result["llm_inputs"]] == [
        ("extract", "prompt-a-extract.md", 2)
    ]
    ext = result["context_length"][cl.GROUP_EXTRACT]
    assert (ext[CORRECT], ext[WRONG], ext[MISSING]) == (4, 0, 0)  # court_district 待定不计
    dumped = json.dumps([result["llm_inputs"], result["context_length"]], ensure_ascii=False)
    assert "XX0001" not in dumped and "审批表" not in dumped


# ── 线上运行日志 ──────────────────────────────────────────────────────────────
def _line(node, prompt, tokens, ts="2026-12-01T00:00:00.000+00:00", event="llm_call"):
    return json.dumps({"ts": ts, "event": event, "node": node, "prompt": prompt, "prompt_tokens": tokens})


def test_percentile_nearest_rank():
    assert percentile([5], 90) == 5
    assert percentile([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], 50) == 5
    assert percentile([10, 1, 9, 2, 8, 3, 7, 4, 6, 5], 90) == 9
    with pytest.raises(ValueError):
        percentile([], 50)


def test_summarize_groups_by_node_and_template():
    lines = [
        _line("extract", "prompt-a-extract.md@aaaa1111", 3000),
        _line("extract", "prompt-a-extract.md@bbbb2222", 5000),  # 同模板改过一版：合并，版本数 2
        _line("ocr_augment", "prompt-a-clauses.md@cccc3333", 20000),
        _line("ocr_augment", "prompt-a-clauses.md@cccc3333", None),  # 没有用量：单列
        _line("extract", "prompt-a-extract.md@aaaa1111", 99999, event="node"),  # 不是 llm_call
        "坏行",
    ]
    groups = summarize(lines, None)
    ext = groups[("extract", "prompt-a-extract.md")]
    assert sorted(ext["tokens"]) == [3000, 5000] and len(ext["versions"]) == 2
    assert groups[("ocr_augment", "prompt-a-clauses.md")]["no_usage"] == 1
    out = render(groups).splitlines()
    assert out[1].startswith("ocr_augment\tprompt-a-clauses.md\t1\t20000\t20000\t20000")  # P90 最大的排最前


def test_script_reads_rotated_logs(tmp_path):
    log = tmp_path / "run.jsonl"
    log.write_text(_line("extract", "prompt-a-extract.md@aaaa1111", 3000) + "\n", encoding="utf-8")
    (tmp_path / "run-2026-11-30.jsonl").write_text(
        _line("extract", "prompt-a-extract.md@aaaa1111", 7000) + "\n", encoding="utf-8")
    out = subprocess.run([sys.executable, "-I", str(_SCRIPT), str(log), "--days", "0"],
                         capture_output=True, text=True, check=True).stdout
    assert "extract\tprompt-a-extract.md\t2\t3000\t7000\t7000\t1\t0" in out


# ── token ÷ 字符数校准 ────────────────────────────────────────────────────────
def _cal_line(node, model, tokens, chars=None, cjk=None, prompt="prompt-a-extract.md@aaaa1111"):
    rec = {"ts": "2026-12-01T00:00:00.000+00:00", "event": "llm_call", "node": node, "prompt": prompt,
           "model": model, "prompt_tokens": tokens}
    if chars is not None:
        rec |= {"prompt_chars": chars, "prompt_cjk_chars": cjk}
    return json.dumps(rec)


_CAL_LINES = [
    _cal_line("extract", "deepseek-flash", 700, 1000, 800),  # 估算 540：真实/估算 1.30
    _cal_line("extract", "deepseek-flash", 300, 1000, 500),  # 估算 450：真实/估算 0.67
    _cal_line("extract", "deepseek-flash", 500),  # 加字段之前的旧记录：单列，不进比值
    _cal_line("extract", "deepseek-flash", None, 1000, 800),  # 没有用量：不进校准表
    _cal_line("ocr_augment", "deepseek-flash", 540, 1000, 800, prompt="prompt-a-clauses.md@cccc3333"),
    _cal_line("extract", "qwen-test", 1000, 1000, 1000),  # 备用模型分词不同：单独一组
]


def test_estimate_from_counts_matches_eval_estimate():
    text = "甲方应付款ABC 12"
    assert estimate_from_counts(len(text), 5) == cl.estimate_tokens(text) == round(5 * 0.6 + 6 * 0.3)


@pytest.mark.parametrize(("ratios", "verdict"), [([1.3, 1.2], "估算偏低"), ([0.5], "估算偏高"),
                                                 ([1.05, 0.95], "接近"), ([], "—")])
def test_estimate_verdict(ratios, verdict):
    assert estimate_verdict(ratios) == verdict


def test_calibration_groups_by_node_prompt_model_and_counts_old_records():
    groups = summarize_calibration(_CAL_LINES, None)
    ext = groups[("extract", "prompt-a-extract.md", "deepseek-flash")]
    assert ext["chars"] == [1000, 1000] and ext["ratios"] == [0.7, 0.3] and ext["no_chars"] == 1
    assert [round(r, 3) for r in ext["est_ratios"]] == [1.296, 0.667]
    assert ext["cjk_shares"] == [0.8, 0.5]
    total = groups[("（全部）", "（全部）", "deepseek-flash")]
    assert len(total["chars"]) == 3 and total["no_chars"] == 1
    assert groups[("extract", "prompt-a-extract.md", "qwen-test")]["ratios"] == [1.0]

    out = render_calibration(groups).splitlines()
    assert out[0].startswith("节点\t提示词\t模型\t有字符数条数")
    # 每个模型先列汇总行，再按条数列各节点；比值 P50 取实际出现过的值
    assert out[1] == "（全部）\t（全部）\tdeepseek-flash\t3\t1000\t1000\t1000\t80%\t0.540\t0.300\t0.700" \
                     "\t1.00\t0.67\t1.30\t接近\t1"
    assert out[2] == "extract\tprompt-a-extract.md\tdeepseek-flash\t2\t1000\t1000\t1000\t50%\t0.300\t0.300\t0.700" \
                     "\t0.67\t0.67\t1.30\t估算偏高\t1"
    assert out[3].startswith("ocr_augment\tprompt-a-clauses.md\tdeepseek-flash\t1\t")
    assert out[4].startswith("（全部）\t（全部）\tqwen-test\t1\t") and out[4].endswith("\t1.67\t1.67\t1.67\t估算偏低\t0")


def test_calibration_old_log_only_shows_count_without_ratio():
    out = render_calibration(summarize_calibration([_cal_line("extract", "deepseek-flash", 500)], None))
    assert out.splitlines()[1] == "（全部）\t（全部）\tdeepseek-flash\t0" + "\t—" * 11 + "\t1"


def test_script_prints_calibration_table(tmp_path):
    log = tmp_path / "run.jsonl"
    log.write_text("\n".join(_CAL_LINES) + "\n", encoding="utf-8")
    out = subprocess.run([sys.executable, "-I", str(_SCRIPT), str(log), "--days", "0"],
                         capture_output=True, text=True, check=True).stdout
    assert "token ÷ 字符数校准" in out and "中文字符 × 0.6 + 其他字符 × 0.3" in out
    assert "extract\tprompt-a-extract.md\tqwen-test\t1\t1000" in out
