# 派生字段照抄上游时抄来的「律师…」出处不算律师改过这一栏（#433）：分析暂停时改过的上游字段，审核页再改一次，
# 派生字段要跟着变；律师直接改派生字段的仍以律师为准。主体、金额、条款全部虚构。
import asyncio
import copy
import json
from datetime import date
from pathlib import Path

import pytest

from app.agent.nodes import _apply_decisions
from app.services import branch_registry, derived_fields
from app.services.complaint_renderer import render_complaint
from app.services.derived_fields import apply_derived_fields
from app.services.lawyer_source import is_lawyer_confirmed
from app.services.material_location import locate_noted_fields
from app.services.review_checks import case_checks
from app.services.validators import run_all_checks
from scripts.case_eval.runner import run_case

FIXTURES = Path(__file__).resolve().parents[1] / "eval_fixtures"


@pytest.fixture(autouse=True)
def _fixed_today(monkeypatch):
    monkeypatch.setattr(derived_fields, "_today", lambda: date(2099, 6, 1))


def _node(value, src="《虚构审批表.pdf》第1页", **extra) -> dict:
    return {"value": value, "src": src, **extra}


def _amounts(**extra) -> dict:
    return {
        "contract_type": _node("安装合同"),
        "total_amount": _node("500000", page=1),
        "paid_amount": _node("388889"),
        "unpaid_amount": _node("100000", page=1),
        **extra,
    }


def _at_pause(fields: dict, **values) -> dict:
    """律师在分析暂停时（冲突断点）改字段：写回后重推，同 nodes.validate_node。"""
    out = {k: dict(node) if isinstance(node, dict) else node for k, node in fields.items()}  # 不改传入的字段
    return apply_derived_fields(_apply_decisions(out, values))


def _on_review(fields: dict, **values) -> dict:
    """律师在审核页改字段：写回同前端 applyEditMap（只换 value、src，derived 标记留着），重推同 prepare_fields。"""
    out = dict(fields)
    for key, value in values.items():
        out[key] = {**(out.get(key) or {}), "value": value, "src": "律师人工确认修改"}
    return apply_derived_fields(out)


_LOCATION = "《虚构安装合同.pdf》第2页"
_DAILY = {
    "breach_interest_rate_text": _node("每日违约金200元", "《虚构安装合同.pdf》第3页"),
    "breach_clause_text": _node("甲方逾期付款的，每逾期一日，应向乙方支付违约金200元。", "《虚构安装合同.pdf》第3页"),
    "acceptance_latest_date": _node("2099-01-10"),
    "payment_clause_text": _node("电梯验收合格后30日内，甲方付清全部合同价款。", _LOCATION),
}

# (案件字段, 律师改的上游字段, 照抄它的派生字段, 出处里写的栏目名, 第一次改成, 第二次改成)
COPIES = {
    "诉请金额": (_amounts(), "unpaid_amount", "claim_amount", "未付金额", "111111", "333333"),
    "合同总价": (_amounts(), "total_amount", "contract_total_stated", "合同总价", "499999", "722222"),
    "合同总价（设备款没读到）": (
        _amounts(contract_equipment_amount=_node(None, "《虚构一体化合同.pdf》价格表没读到")),
        "total_amount", "contract_total_stated", "合同总价", "499999", "722222",
    ),
    "付款条款位置": (
        _amounts(payment_clause_location=_node("第5条", _LOCATION)),
        "payment_clause_location", "payment_cite_location", "付款条款位置", "第6条", "第7条",
    ),
    "付款条款位置（取原文出处里更细的）": (
        _amounts(
            payment_clause_location=_node("第3条", _LOCATION),
            payment_clause_text=_node("甲方按进度付款。", "《虚构安装合同.pdf》第4.2条"),
        ),
        "payment_clause_location", "payment_cite_location", "付款条款位置", "第4条", "第7条",
    ),
    "付款条款（归纳）": (
        _amounts(payment_clause_summary=_node("甲方按进度付款", _LOCATION)),
        "payment_clause_summary", "payment_cite_text", "付款条款", "甲方分期付款", "甲方一次付清",
    ),
    "付款条款（原文）": (
        _amounts(payment_clause_text=_node("甲方按进度付款。", _LOCATION)),
        "payment_clause_text", "payment_cite_text", "付款条款", "甲方分期付款。", "甲方一次付清。",
    ),
    "违约金起算日清空": (_amounts(**_DAILY), "penalty_start_date", "penalty_amount", "违约金起算日", "", "2099-05-31"),
}


@pytest.mark.parametrize("fields, upstream, copied, label, first, second", COPIES.values(), ids=COPIES)
def test_copied_field_follows_a_second_edit(fields, upstream, copied, label, first, second):
    analysed = apply_derived_fields(copy.deepcopy(fields))
    paused = _at_pause(analysed, **{upstream: first})
    # 只在暂停时改：值照旧，出处写明依据哪一栏，不写成律师改的这一栏
    assert paused[copied]["src"].startswith(f"依据「{label}」：律师确认修改"), paused[copied]
    # 审核页再改一次：与没在暂停时改过、直接改成这个值完全一样
    twice, once = _on_review(paused, **{upstream: second}), _on_review(analysed, **{upstream: second})
    assert twice == once
    assert twice[copied]["value"] != paused[copied]["value"]
    # 审核页没再改，重推结果不变
    assert apply_derived_fields(copy.deepcopy(paused)) == paused


def test_amounts_in_complaint_follow_the_second_edit():
    paused = _at_pause(_amounts(), unpaid_amount="111111")
    assert (paused["claim_amount"]["value"], paused["payable_amount"]["value"]) == ("111111", "500000")
    assert paused["debt_term"]["value"] == "剩余合同款"
    edited = _on_review(paused, unpaid_amount="333333")
    assert edited["claim_amount"]["value"] == "333333"
    assert edited["payable_amount"]["value"] == "722222"
    assert edited["unpaid_note"]["value"] == "（722222-388889）"
    assert edited["debt_term"]["value"] == "到期合同款"
    # 起诉状：诉请第 1 项、利息基数、尚欠金额都写新的，不留旧的
    text = render_complaint(edited)
    assert "111111" not in text and "以¥333333元为基数" in text
    # 清空：诉请金额不留旧的
    assert _on_review(paused, unpaid_amount="")["claim_amount"]["value"] is None


def test_confirmed_amount_gets_no_pending_mark():
    # 律师改过的金额在起诉状里不标待核实；出处换了写法也一样
    paused = _at_pause(_amounts(unpaid_amount=_node("100000", "《虚构审批表.pdf》（OCR识别，请核实）")),
                       unpaid_amount="111111", total_amount="500000")
    assert not any(c.is_conflict for c in run_all_checks(paused))
    text = render_complaint(paused)
    assert "以¥111111元为基数" in text and "合同总价为¥500000元" in text


@pytest.mark.parametrize("changed_at_pause", [False, True])
@pytest.mark.parametrize("copied, upstream", [("claim_amount", "unpaid_amount"), ("contract_total_stated", "total_amount")])
def test_lawyers_own_edit_is_kept(copied, upstream, changed_at_pause):
    fields = apply_derived_fields(_amounts())
    if changed_at_pause:
        fields = _at_pause(fields, **{upstream: "111111"})
    own = _on_review(fields, **{copied: "60000"})
    assert own[copied]["derived"] and is_lawyer_confirmed(own[copied])  # derived 标记还在，不能拿它区分
    later = _on_review(own, **{upstream: "333333"})
    assert later[copied]["value"] == "60000" and later[copied]["src"] == "律师人工确认修改"
    # 清空也算律师定的，不补回
    assert _on_review(_on_review(fields, **{copied: ""}), **{upstream: "333333"})[copied]["value"] == ""


def test_saved_case_with_old_copied_source_recovers():
    # #433 之前保存的案件：诉请金额已带着抄来的「律师确认修改」
    copy_of = {"derived": True, "src": "律师确认修改"}
    old = _amounts(
        total_amount=_node("499999", "律师确认修改"), unpaid_amount=_node("111111", "律师确认修改"),
        claim_amount={"value": "111111", **copy_of}, contract_total_stated={"value": "499999", **copy_of},
    )
    edited = _on_review(old, unpaid_amount="333333", total_amount="722222")
    assert edited["claim_amount"]["value"] == "333333"
    assert edited["contract_total_stated"]["value"] == "722222"
    # 审核页直接改过的（「律师人工确认修改」）不动
    own = _on_review({**old, "claim_amount": {**old["claim_amount"], "value": "60000", "src": "律师人工确认修改"}},
                     unpaid_amount="333333")
    assert own["claim_amount"]["value"] == "60000"


def test_copied_fields_are_never_asked_at_the_conflict_pause():
    # 认旧会话的前提：冲突断点只问校验涉及的字段，照抄的派生字段不在里面；以后加进去要先改 _was_copied
    checks = case_checks({}, [], {"missing": [], "notes": ""})
    asked = {key for check in checks for key in check.related_fields}
    copied = set(derived_fields._COPIED_FROM)
    assert copied == {case[2] for case in COPIES.values()}
    assert not asked & copied


@pytest.mark.parametrize("upstream, copied, extra", [
    ("unpaid_amount", "claim_amount", {}),
    # 设备款没读到：出处后面接的说明写着合同文件名，页码却是改之前那个值在审批表里的页
    ("total_amount", "contract_total_stated",
     {"contract_equipment_amount": _node(None, "《虚构一体化合同.pdf》价格表未读到「总计」，请律师核实")}),
])
def test_copied_field_is_explained_as_derived_in_material_panel(upstream, copied, extra):
    # 材料面板：不再当成律师改的（没有定位），按派生字段说明；旧值的页码等不带过来，不跳到别的材料的同一页
    old = {"page": 2, "source_file": "虚构审批表.pdf", "verified": True, "anchor": "500000", "channel": "ocr"}
    fields = _amounts(**extra)
    fields[upstream] = {**fields[upstream], **old}
    analysed = apply_derived_fields(fields)
    paused = _at_pause(analysed, **{upstream: "111111"})
    files = [
        {"filename": name, "file_id": name, "is_scanned": True, "page_count": 3}
        for name in ("虚构审批表.pdf", "虚构一体化合同.pdf")
    ]
    located = locate_noted_fields("r1", paused, files, [], set())
    assert located[copied] == {"reason": "derived", "source": "rule"}
    assert not {"page", "source_file", "verified", "anchor"} & set(paused[copied])
    assert paused[copied]["channel"] == "ocr"


# ── 通用检查 ──────────────────────────────────────────────────────────────────
def _other_values(cases: dict[str, dict]) -> dict[str, list]:
    """各字段在全部虚构案卷里出现过的取值：拿别的案件的真实写法来改，比随手造的更像律师会填的。"""
    seen: dict[str, list] = {}
    for fields in cases.values():
        for key, node in fields.items():
            value = node.get("value") if isinstance(node, dict) else None
            if value not in (None, "") and value not in seen.setdefault(key, []):
                seen[key].append(value)
    return seen


def test_every_fixture_field_edited_twice_equals_last_edit(monkeypatch):
    """
    全部虚构案卷、每个字段：先在暂停时改成别的值，审核页再清空，结果与只在审核页清空完全相同；
    暂停时改过、审核页清空之后，除了改的那一栏，没有别的字段变成「律师改过」。新加的派生规则照抄上游出处时也由这里
    守着，抄的是哪一栏没登记到 _COPIED_FROM 的也查出来。
    虚构案卷走不到的规则（如按日违约金）查不到，靠上面的 COPIES 逐项测。
    """
    monkeypatch.setattr(branch_registry, "BRANCH_INFO_PATH", str(FIXTURES / "branch_info.json"))
    dirs = sorted(p.parent for p in FIXTURES.glob("*/expected.json"))
    assert dirs

    async def run_all() -> dict[str, dict]:
        return {d.name: await run_case(str(d), mode="replay", strict=True) for d in dirs}

    results = asyncio.run(run_all())
    assert not [r["error"] for r in results.values() if r["error"]]
    cases = {name: r["fields"] for name, r in results.items()}
    values = _other_values(cases)
    problems: set[str] = set()
    for name, fields in cases.items():
        as_of = json.loads((FIXTURES / name / "expected.json").read_text(encoding="utf-8")).get("as_of")
        day = date.fromisoformat(as_of) if as_of else date(2099, 6, 1)
        monkeypatch.setattr(derived_fields, "_today", lambda day=day: day)
        for key, seen in values.items():
            current = (fields.get(key) or {}).get("value")
            other = next((v for v in seen if v != current), "虚构值")
            paused = _at_pause(fields, **{key: other})
            twice, once = _on_review(paused, **{key: ""}), _on_review(fields, **{key: ""})
            for when, after in (("改", paused), ("清空", once)):
                problems |= {
                    f"{name}：{when} {key} 后 {k} 变成律师改过" for k, node in after.items()
                    if k != key and is_lawyer_confirmed(node) and not is_lawyer_confirmed(fields.get(k))
                }
                problems |= {f"{name}：{k} 没登记到 _COPIED_FROM" for k, node in after.items()
                             if isinstance(node, dict) and "其他栏目" in str(node.get("src"))}
            problems |= {f"{name}：改两次 {key} 后 {k} 不对" for k in once if twice.get(k) != once[k]}
    assert not problems, "\n".join(sorted(problems)[:20])
