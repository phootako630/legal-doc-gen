# eval 基线门槛（#82）：变差 / 缓存未命中 / 运行出错 / 基线缺案件失败，变好只提示
from scripts.case_eval import baseline
from scripts.case_eval.scoring import CORRECT, MISSING, PENDING, WRONG


def _r(key, verdict, source_ok=None, silent=False):
    return {"key": key, "verdict": verdict, "source_ok": source_ok, "silent": silent,
            "expected": "标准", "actual": "系统"}


def _case(name, results, error=None, misses=()):
    return {"case": name, "results": results, "error": error, "stats": {"misses": list(misses)}}


BASE = {"cases": {"甲": {
    "a": {"verdict": CORRECT, "source_ok": True, "silent": False},
    "b": {"verdict": MISSING, "source_ok": None, "silent": False},
    "c": {"verdict": WRONG, "source_ok": None, "silent": True},
    "d": {"verdict": PENDING, "source_ok": None, "silent": False},
}}}


def test_same_as_baseline_passes():
    gate = baseline.compare(BASE, [_case("甲", [_r("a", CORRECT, True), _r("b", MISSING), _r("c", WRONG, silent=True)])], "fx")
    assert not gate.failed and not gate.improvements


def test_regressions_fail_and_name_case_and_field():
    gate = baseline.compare(BASE, [_case("甲", [
        _r("a", CORRECT, False),            # 来源由对变错
        _r("b", WRONG, silent=True),        # 缺失 → 错误（更危险）
        _r("c", WRONG, silent=True),
    ])], "fx")
    assert gate.failed
    assert len(gate.regressions) == 2
    assert gate.regressions[0].startswith("甲 / a：正确 → 正确，来源错误")
    assert gate.regressions[1].startswith("甲 / b：缺失 → 错误，静默错误")


def test_improvements_do_not_fail():
    gate = baseline.compare(BASE, [_case("甲", [_r("a", CORRECT, True), _r("b", CORRECT), _r("c", MISSING)])], "fx")
    assert not gate.failed
    assert len(gate.improvements) == 2  # 缺失 → 正确；错误 → 缺失
    assert "--update-baseline" in baseline.render(gate, "fx/baseline.json")


def test_wrong_to_missing_is_better_and_pending_ignored():
    gate = baseline.compare(BASE, [_case("甲", [_r("c", MISSING), _r("d", WRONG)])], "fx")
    assert not gate.failed and len(gate.improvements) == 1


def test_cache_miss_fails_with_rerecord_command():
    # OCR 未命中在线程里被当作单页失败跳过，案件本身没出错：看调用统计
    gate = baseline.compare(BASE, [_case("甲", [_r("a", CORRECT, True)], misses=["OCR"])], "eval_fixtures")
    assert gate.failed
    assert "--case 甲 --mode live" in gate.errors[0] and "rm -rf eval_fixtures/甲/cache" in gate.errors[0]


def test_run_error_and_unknown_case_fail():
    gate = baseline.compare(BASE, [_case("甲", [], error="ValueError: 坏了"), _case("乙", [_r("a", CORRECT)])], "fx")
    assert gate.failed
    assert gate.errors[0] == "甲：运行出错 ValueError: 坏了"
    assert "基线里没有这个案件" in gate.errors[1]


def test_snapshot_roundtrip(tmp_path):
    cases = [_case("甲", [_r("a", CORRECT, True)]), _case("乙", [], error="x")]
    path = tmp_path / "baseline.json"
    baseline.save(str(path), cases)
    data = baseline.load(str(path))
    assert data == {"cases": {"甲": {"a": {"verdict": CORRECT, "source_ok": True, "silent": False}}}}
    assert "系统" not in path.read_text(encoding="utf-8")  # 只存结论，不存取值


# LLM 裁判（#90 第 4 步）：裁判结论变化、裁判缓存未命中只提示，不让门槛失败
def _j(key, judge, reason="理由"):
    return {**_r(key, PENDING), "match": "judge", "judge_verdict": judge, "judge_reason": reason}


JBASE = {"cases": {"甲": {"h": {"verdict": PENDING, "source_ok": None, "silent": False, "judge": "一致"}}}}


def test_judge_change_only_warns():
    gate = baseline.compare(JBASE, [_case("甲", [_j("h", "不一致", "移交对象不同")])], "fx")
    assert not gate.failed and not gate.regressions
    assert gate.warnings == ["甲 / h：裁判结论 一致 → 不一致（移交对象不同）"]
    text = baseline.render(gate, "fx/baseline.json")
    assert "LLM 裁判提示" in text and "与基线一致，通过。" in text
    assert not baseline.compare(JBASE, [_case("甲", [_j("h", "一致")])], "fx").warnings


def test_judge_cache_miss_warns_but_other_miss_still_fails():
    gate = baseline.compare(JBASE, [_case("甲", [_j("h", "未裁判")], misses=["裁判"])], "fx")
    assert not gate.failed
    assert any("裁判缓存未命中" in w for w in gate.warnings)
    assert any("一致 → 未裁判" in w for w in gate.warnings)
    gate = baseline.compare(JBASE, [_case("甲", [_j("h", "未裁判")], misses=["裁判", "LLM"])], "fx")
    assert gate.failed and "严格回放缓存未命中" in gate.errors[0]


def test_snapshot_keeps_judge_verdict_only_for_judge_fields(tmp_path):
    path = tmp_path / "baseline.json"
    baseline.save(str(path), [_case("甲", [_j("h", "一致"), _r("a", CORRECT, True)])])
    data = baseline.load(str(path))["cases"]["甲"]
    assert data["h"]["judge"] == "一致" and "judge" not in data["a"]


def test_judge_coverage_loss_warns():
    # 基线里交给裁判的字段，这次被删或不再配 judge：提示「→ 未裁判」，不让裁判回放悄悄消失（#155 评审）
    gate = baseline.compare(JBASE, [_case("甲", [])], "fx")
    assert not gate.failed and gate.warnings == ["甲 / h：裁判结论 一致 → 未裁判（这次没有这个字段，expected.json 里被删了？）"]
    gate = baseline.compare(JBASE, [_case("甲", [{**_r("h", CORRECT), "match": "text"}])], "fx")
    assert not gate.failed and "这次不再交给裁判，按「text」比对" in gate.warnings[0]


def test_new_judge_field_prompts_baseline_update():
    gate = baseline.compare(JBASE, [_case("甲", [_j("h", "一致"), _j("k", "不一致")])], "fx")
    assert not gate.failed
    assert gate.warnings == ["甲 / k：新交给裁判的字段（不一致），确认后用 --update-baseline 写入基线"]


def test_missing_expected_reminder_fails():
    # expected.json 的 reminders 里列了、这次没出现的提醒：字段打分看不到，门槛单独判失败（#171 评审）
    ok = [_r("a", CORRECT, True), _r("b", MISSING), _r("c", WRONG, silent=True)]
    case = _case("甲", ok) | {"missing_reminders": ["unpaid_total_match"]}
    gate = baseline.compare(BASE, [case], "fx")
    assert gate.failed and gate.regressions == ["甲：应出现的提醒没有出现：unpaid_total_match"]
    assert not baseline.compare(BASE, [_case("甲", ok) | {"missing_reminders": []}], "fx").failed


def test_review_normal_extra_flag_is_regression(tmp_path):
    # review 写「正常」的字段（#205）：基线只给这些字段记 review_ok，正常 → 多余提醒算变差
    r_ok = {**_r("e", CORRECT), "review_ok": True}
    r_extra = {**_r("e", CORRECT), "review_ok": False}
    path = tmp_path / "baseline.json"
    baseline.save(str(path), [_case("乙", [r_ok, _r("a", CORRECT, True)])])
    saved = baseline.load(str(path))
    assert saved["cases"]["乙"]["e"]["review_ok"] is True
    assert "review_ok" not in saved["cases"]["乙"]["a"]
    gate = baseline.compare(saved, [_case("乙", [r_extra, _r("a", CORRECT, True)])], "fx")
    assert gate.failed and gate.regressions[0].startswith("乙 / e：正确 → 正确，多余提醒")
    gate = baseline.compare(
        {"cases": {"乙": {"e": {**saved["cases"]["乙"]["e"], "review_ok": False}}}}, [_case("乙", [r_ok])], "fx"
    )
    assert not gate.failed and len(gate.improvements) == 1


def test_page_wrong_is_regression(tmp_path):
    # 填了 page 的字段（#353）：基线只给这些字段记 page_ok，页码由对变错算变差，由错变对只提示
    r_ok = {**_r("p", CORRECT), "page_ok": True}
    r_cover = {**_r("p", CORRECT), "page_ok": False, "expected_page": 3, "actual_page": 1}
    path = tmp_path / "baseline.json"
    baseline.save(str(path), [_case("丙", [r_ok, _r("a", CORRECT, True)])])
    saved = baseline.load(str(path))
    assert saved["cases"]["丙"]["p"]["page_ok"] is True
    assert "page_ok" not in saved["cases"]["丙"]["a"]
    gate = baseline.compare(saved, [_case("丙", [r_cover, _r("a", CORRECT, True)])], "fx")
    assert gate.failed and gate.regressions[0].startswith("丙 / p：正确 → 正确，页码错误")
    gate = baseline.compare(
        {"cases": {"丙": {"p": {**saved["cases"]["丙"]["p"], "page_ok": False}}}}, [_case("丙", [r_ok])], "fx"
    )
    assert not gate.failed and len(gate.improvements) == 1
