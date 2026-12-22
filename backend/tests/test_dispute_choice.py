# 争议条款选项识别（services/dispute_choice）：一张「条款写法 → 情况 → 文书类型 / 提示」表，
# 先直接测纯函数（情况、选中项），再逐条经 apply_derived_fields 端到端核对文书类型与出处提示；另有选中项截取
# 与几条管辖端到端。写法来自确认单（八）第 1 题与 #167、#183 各轮评审（原分散在 test_confirm_8_9_review.py、
# test_jurisdiction_fixes.py，#184 合并）。全部虚构数据。
import pytest

from app.services.complaint_renderer import render_complaint
from app.services.derived_fields import apply_derived_fields
from app.services.dispute_choice import (
    CHOICE_NOTES,
    CHOICE_UNDETERMINED_NOTE,
    DEFAULT_LITIGATION_NOTE,
    PICK_UNLOCATED_NOTE,
    choice_note,
    classify_choice,
    compact,
    selected_dispute_option,
)

LIT_DOC, ARB_DOC = "民事起诉状", "仲裁申请书"
_LIT, _ARB = "向工程所在地法院提起诉讼", "向工程所在地仲裁委员会提请仲裁"
_OPTS = f"(1){_LIT}；(2){_ARB}。"
_ANY = "任何一方可以按以下方式____解决："  # 引导语处有空格

# 选项编号可能手填在引导语的空格里：{pick} 处换成各种写法
_CLAUSE_17 = (
    "17.2 因设备的质量问题发生争议时，由技术质量监督单位进行质量鉴定。除设备的质量问题外，凡与合同履行有关而引起的"
    "一切争议，买卖双方应首先通过友好协商解决，如经协商后仍不能达成协议时，任何一方可以按以下方式 {pick} 解决"
    "(具体项目签约时由甲方选择)：(1)向工程所在地法院提起诉讼；(2)向工程所在地仲裁委员会提请仲裁。"
    "在争议审理期间，合同其他部分仍应继续履行。"
)
_UNPICKED = (
    "17.2 凡与合同履行有关而引起的一切争议，买卖双方应首先通过友好协商解决，如经协商后仍不能达成协议时，"
    f"{_ANY}{_OPTS}在争议审理期间，合同其他部分仍应继续履行。"
)

# (条款写法, 情况, 文书类型)。提示由情况决定：default / unlocated / undetermined 各带一种，picked / none 不带
CASES = [
    # ── picked：写明了选哪项、定位得到，只按选中项判 ──
    pytest.param(_CLAUSE_17.format(pick="1"), "picked", LIT_DOC, id="picked-lead-1"),
    pytest.param(_CLAUSE_17.format(pick="2"), "picked", ARB_DOC, id="picked-lead-2"),
    pytest.param(_CLAUSE_17.format(pick="_1"), "picked", LIT_DOC, id="picked-underscore"),  # OCR 成「方式_1解决」
    pytest.param(_CLAUSE_17.format(pick="__1__"), "picked", LIT_DOC, id="picked-in-blank"),
    pytest.param(_CLAUSE_17.format(pick="１"), "picked", LIT_DOC, id="picked-fullwidth"),
    pytest.param(_CLAUSE_17.format(pick="（1）"), "picked", LIT_DOC, id="picked-bracketed"),
    pytest.param(f"任何一方可以按以下方式解决：{_OPTS}双方选择第(2)种方式。", "picked", ARB_DOC, id="picked-after-list"),
    pytest.param(f"任何一方可以按以下方式解决：{_OPTS}本合同选定第(2)项。", "picked", ARB_DOC, id="picked-selected-item"),
    pytest.param(f"任何一方可以按以下方式解决：(1)□{_LIT}；(2)☑{_ARB}。", "picked", ARB_DOC, id="picked-checkbox"),
    *(
        pytest.param(f"任何一方可以按以下方式解决：(1){mark}{_LIT}；(2)□{_ARB}。", "picked", LIT_DOC, id=f"picked-mark-{i}")
        for i, mark in enumerate("✓✔√■")
    ),
    pytest.param(f"任何一方可以按以下方式②解决：{_OPTS}", "picked", ARB_DOC, id="picked-circled"),
    pytest.param(f"任何一方可以按以下方式【2】解决：{_OPTS}", "picked", ARB_DOC, id="picked-square-bracket"),
    pytest.param(f"任何一方可以按以下方式1解决：1、{_LIT}；2、向上海仲裁委员会提请仲裁。", "picked", LIT_DOC,
                 id="picked-dun-numbering"),
    # 选项前后的「诉讼或仲裁」「仲裁裁决为终局」不改选中的诉讼（#167 复审）
    pytest.param("双方可诉讼或仲裁，按以下方式1解决：(1)向工程所在地法院起诉；(2)向甲仲裁委员会申请仲裁。",
                 "picked", LIT_DOC, id="picked-lit-arb-words-before"),
    pytest.param("按以下方式1解决：(1)向工程所在地法院起诉；(2)向甲仲裁委员会申请仲裁。仲裁裁决为终局裁决。",
                 "picked", LIT_DOC, id="picked-lit-arb-words-after"),
    # ── default：列了诉讼和仲裁、明确没选（看得到空格或「之一」），先按诉讼（确认单（八）第 1 题）──
    pytest.param(_UNPICKED, "default", LIT_DOC, id="default-preamble"),
    pytest.param(_CLAUSE_17.format(pick="___").replace(" ", ""), "default", LIT_DOC, id="default-17-blank"),
    pytest.param(f"{_ANY}{_OPTS}", "default", LIT_DOC, id="default-underscore"),
    pytest.param(f"任何一方可以按以下方式（ ）解决：{_OPTS}", "default", LIT_DOC, id="default-empty-paren"),
    pytest.param(f"任何一方可以按下列方式之一解决：{_OPTS}", "default", LIT_DOC, id="default-one-of"),
    pytest.param(f"任何一方可以按以下第（  ）种方式解决：{_OPTS}", "default", LIT_DOC, id="default-nth-fullwidth-paren"),
    pytest.param(f"任何一方可以按以下第(  )种方式解决：{_OPTS}", "default", LIT_DOC, id="default-nth-paren"),
    pytest.param(f"{_ANY}①{_LIT}；②{_ARB}。", "default", LIT_DOC, id="default-circled-items"),
    pytest.param(f"{_ANY}1、{_LIT}；2、{_ARB}。", "default", LIT_DOC, id="default-dun-items"),
    pytest.param(f"{_ANY}1.{_LIT}；2.{_ARB}。", "default", LIT_DOC, id="default-dot-items"),
    pytest.param(f"{_ANY}一、{_LIT}；二、{_ARB}。", "default", LIT_DOC, id="default-cn-items"),
    pytest.param(f"{_ANY}{_OPTS}在争议审理期间，合同其他部分仍应继续履行。", "default", LIT_DOC, id="default-boilerplate"),
    pytest.param(f"任何一方可以按以下方式    解决：{_OPTS}", "default", LIT_DOC, id="default-space-only-blank"),
    pytest.param(f"任何一方可以按以下方式　　解决：{_OPTS}", "default", LIT_DOC, id="default-two-ideographic-spaces"),
    # 选择痕迹只在引导语到列表后那一句之间找：引导语之前的「选定」不算
    pytest.param(f"本合同由甲方选定的单位安装。{_ANY}{_OPTS}", "default", LIT_DOC, id="default-trace-before-lead"),
    # ── unlocated：选项附近写了选择，却定位不到选中项：按条款全文（出现仲裁即仲裁）并提示 ──
    pytest.param(_CLAUSE_17.format(pick="3").replace(" ", ""), "unlocated", ARB_DOC, id="unlocated-17-pick-3"),
    pytest.param(f"任何一方可以按以下方式解决：{_OPTS}双方选择第(5)种方式。", "unlocated", ARB_DOC, id="unlocated-out-of-range"),
    pytest.param(f"任何一方可以按以下方式解决：(1)☒{_LIT}；(2)□{_ARB}。", "unlocated", ARB_DOC, id="unlocated-crossed-box"),
    pytest.param(f"任何一方可以按以下方式解决：(1)☑{_LIT}；(2)☑{_ARB}。", "unlocated", ARB_DOC, id="unlocated-both-checked"),
    # ── undetermined：同时写了诉讼和仲裁、判不清是否已选 / 选哪项：按条款全文并提示 ──
    pytest.param(_CLAUSE_17.format(pick="").replace(" ", ""), "undetermined", ARB_DOC, id="undetermined-17-no-blank"),
    pytest.param("协商不成的，任何一方可向工程所在地法院起诉，也可向工程所在地仲裁委员会申请仲裁。", "undetermined", ARB_DOC,
                 id="undetermined-either-court"),  # 不分项列出
    pytest.param(f"{_ANY}(1)向甲方所在地法院起诉；(2)向乙方所在地法院起诉；(3){_ARB}。", "undetermined", ARB_DOC,
                 id="undetermined-two-litigation"),
    pytest.param(f"任何一方可以按以下方式Ⅱ解决：{_OPTS}", "undetermined", ARB_DOC, id="undetermined-roman-pick"),
    # 没有空格、编号认不出（#183 第四轮评审）
    pytest.param(f"双方同意按以下方式：{_OPTS}双方选第二种方式。", "undetermined", ARB_DOC, id="undetermined-pick-second"),
    pytest.param(f"发生争议按以下方式：{_OPTS}双方同意选择仲裁方式解决。", "undetermined", ARB_DOC, id="undetermined-chose-arb"),
    pytest.param(f"任何一方可以按以下方式解决：{_OPTS}本条选择（2）。", "undetermined", ARB_DOC, id="undetermined-choose-2"),
    pytest.param(f"任何一方可以按以下方式解决：{_OPTS}（双方选择：2）", "undetermined", ARB_DOC, id="undetermined-choose-colon"),
    pytest.param(f"双方同意按以下方式：{_OPTS}", "undetermined", ARB_DOC, id="undetermined-colon-only"),
    pytest.param(f"任何一方可以按以下方式解决：{_OPTS}", "undetermined", ARB_DOC, id="undetermined-no-blank"),
    pytest.param(f"任何一方可以按以下方式A解决：(A){_LIT}；(B){_ARB}。", "undetermined", ARB_DOC, id="undetermined-letters"),
    pytest.param(f"{_ANY}Ⅰ.{_LIT}；Ⅱ.{_ARB}。", "undetermined", ARB_DOC, id="undetermined-roman-items"),
    # 引导语与第一项之间有别的字（括号里的说明除外）
    pytest.param(f"任何一方可以按以下方式____解决，双方约定如下：{_OPTS}", "undetermined", ARB_DOC,
                 id="undetermined-words-before-items"),
    # 列表后那一句之后的「选定」不算选择痕迹（不说「写了选择」），但它是套话以外的文字
    pytest.param(f"{_ANY}{_OPTS}在争议审理期间，合同其他部分仍应继续履行。本合同经双方选定的代表签字后生效。",
                 "undetermined", ARB_DOC, id="undetermined-trace-beyond-next-sentence"),
    # 列表后有可能是选择的文字（#183 第五轮评审）
    pytest.param(f"{_ANY}{_OPTS}本合同争议提交工程所在地仲裁委员会仲裁。", "undetermined", ARB_DOC, id="tail-submit-arb"),
    pytest.param(f"{_ANY}{_OPTS}本合同适用第(2)种。", "undetermined", ARB_DOC, id="tail-apply-2"),
    pytest.param(f"{_ANY}{_OPTS}双方确定按第(2)种。", "undetermined", ARB_DOC, id="tail-decide-2"),
    pytest.param(f"{_ANY}{_OPTS}本条款执行第2种。", "undetermined", ARB_DOC, id="tail-execute-2"),
    pytest.param(f"{_ANY}{_OPTS}双方约定以第二项为准。", "undetermined", ARB_DOC, id="tail-second-item"),
    pytest.param(f"{_ANY}{_OPTS}双方约定采用仲裁。", "undetermined", ARB_DOC, id="tail-adopt-arb"),
    pytest.param("按下列方式之一解决：(1)提交上海仲裁委员会仲裁；(2)向工程所在地人民法院起诉。本合同争议适用第(1)种。",
                 "undetermined", ARB_DOC, id="tail-one-of-apply-1"),
    pytest.param(f"{_ANY}{_OPTS}诉讼期间继续履行。双方选择第(1)种。", "undetermined", ARB_DOC, id="tail-after-boilerplate"),
    pytest.param(f"{_ANY}{_OPTS}仲裁费用按本合同约定第8条承担。", "undetermined", ARB_DOC, id="tail-arb-fee"),
    pytest.param(f"{_ANY}{_OPTS}本合同按(2)办理。", "undetermined", ARB_DOC, id="tail-by-2"),
    pytest.param(f"{_ANY}{_OPTS}双方一致以②处理。", "undetermined", ARB_DOC, id="tail-circled-2"),
    # 最后一项之后只允许「……继续履行」这类套话（白名单，#183 第六轮评审）
    pytest.param(f"{_ANY}(1){_LIT}；(2){_ARB}；双方选择后者。", "undetermined", ARB_DOC, id="tail-latter-semicolon"),
    pytest.param(f"{_ANY}(1){_LIT}；(2){_ARB}，双方选第二种。", "undetermined", ARB_DOC, id="tail-second-comma"),
    pytest.param(f"{_ANY}(1){_ARB}；(2){_LIT}。双方确认按前一种。", "undetermined", ARB_DOC, id="tail-former"),
    pytest.param(f"{_ANY}{_OPTS}双方约定方式乙。", "undetermined", ARB_DOC, id="tail-option-yi"),
    pytest.param(f"{_ANY}{_OPTS}双方确认按后者。", "undetermined", ARB_DOC, id="tail-latter"),
    pytest.param(f"{_ANY}{_OPTS}本合同项下争议按第2款。", "undetermined", ARB_DOC, id="tail-paragraph-2"),
    pytest.param(f"{_ANY}{_OPTS}方式：2", "undetermined", ARB_DOC, id="tail-mode-colon-2"),
    pytest.param(f"{_ANY}{_OPTS}本合同约定第8条另有说明的除外。", "undetermined", ARB_DOC, id="tail-article-8"),
    # 常见模板套话也不在白名单里：带这类套话的不先按诉讼
    pytest.param(f"{_ANY}{_OPTS}仲裁裁决是终局的，对双方均有约束力。", "undetermined", ARB_DOC, id="tail-arb-award-final"),
    pytest.param(f"{_ANY}{_OPTS}诉讼费用由败诉方承担。", "undetermined", ARB_DOC, id="tail-litigation-fee"),
    # 纯空格只认引导语处、至少两个（单个全角空格是排版）
    pytest.param(f"任何一方可以按以下方式　解决：{_OPTS}", "undetermined", ARB_DOC, id="undetermined-single-ideographic-space"),
    pytest.param(f"任何一方可以按以下方式解决：{_OPTS}在第  种情形下另行协商。", "undetermined", ARB_DOC,
                 id="undetermined-spaces-away-from-lead"),
    # ── none：没列诉讼、仲裁两种方式 ──
    pytest.param(f"{_ANY}(1)提交虚构仲裁委员会仲裁；(2)提交另一虚构仲裁委员会仲裁。", "none", ARB_DOC, id="none-only-arb-options"),
    pytest.param("因本合同发生的争议，提交某某仲裁委员会仲裁。", "none", ARB_DOC, id="none-no-options"),
]

# 每种提示里律师能认出的关键词（原各测试按这些词断言）
_NOTE_WORDS = {
    "default": ("确认单（八）第 1 题", "先按诉讼"),
    "unlocated": ("未能定位",),
    "undetermined": ("无法判断", "若合同确未选择", "先按诉讼"),
}


@pytest.mark.parametrize(("clause", "kind", "doc"), CASES)
def test_classify_choice(clause, kind, doc):
    got, span = classify_choice(clause)
    assert got == kind
    # 只有 picked / default 带选中项；选中项本身决定诉讼还是仲裁
    assert (span is not None) == (kind in ("picked", "default"))
    if span is not None:
        option = compact(clause)[span[0] : span[1]]
        assert ("仲裁" in option) == (doc == ARB_DOC), option
    assert choice_note(got) == CHOICE_NOTES.get(kind)


def _dispute(clause):
    return apply_derived_fields({
        "dispute_clause_text": {"value": clause, "src": "《虚构合同.pdf》第17条"},
        "project_site": {"value": "上海市杨浦区虚构路1号", "src": "《虚构合同.pdf》第1条"},
    })


@pytest.mark.parametrize(("clause", "kind", "doc"), CASES)
def test_document_kind_and_note(clause, kind, doc):
    node = _dispute(clause)["document_kind"]
    assert node["value"] == doc
    note = choice_note(kind)
    for other in CHOICE_NOTES.values():
        assert (other in node["src"]) == (other == note)
    if note:
        assert "待核实" in node["src"]


def test_note_wording():
    assert CHOICE_NOTES == {
        "default": DEFAULT_LITIGATION_NOTE,
        "unlocated": PICK_UNLOCATED_NOTE,
        "undetermined": CHOICE_UNDETERMINED_NOTE,
    }
    for kind, words in _NOTE_WORDS.items():
        assert all(w in CHOICE_NOTES[kind] for w in words), kind
    assert choice_note("picked") is None and choice_note("none") is None


# ── 选中项截取：去掉没选中的选项，前后文保留（供展示）；没写选哪项、编号对不上原样返回 ──
@pytest.mark.parametrize(
    ("clause", "kept", "dropped"),
    [
        ("任何一方可以按以下方式1解决：(1)向甲方所在地法院提起诉讼；(2)提交某某仲裁委员会仲裁。其他。",
         "(1)向甲方所在地法院提起诉讼", "仲裁"),
        ("双方选择第（二）种方式解决：（一）向乙方所在地人民法院起诉；（二）提交某某仲裁委员会仲裁。",
         "（二）提交某某仲裁委员会仲裁", "人民法院"),
        ("按下列第2项处理：(1)向法院起诉；(2)申请仲裁；(3)其他方式。", "(2)申请仲裁", "向法院起诉"),
    ],
)
def test_selected_option_kept_others_dropped(clause, kept, dropped):
    out = selected_dispute_option(clause)
    assert kept in out and dropped not in out
    assert out.endswith("。") or out.endswith("其他。")


@pytest.mark.parametrize(
    "text",
    [
        *(_CLAUSE_17.format(pick=pick).replace(" ", "") for pick in ("", "___", "3")),  # 没写选哪项、编号对不上
        "因本合同发生的争议，提交某某仲裁委员会仲裁。",  # 没有选项
    ],
)
def test_unpicked_or_no_options_left_as_is(text):
    assert selected_dispute_option(text) == text


# ── 端到端：管辖法院、管辖句、致送也按同一结论 ──
def test_picked_litigation_jurisdiction():
    f = _dispute(_CLAUSE_17.format(pick="1"))
    assert f["court_district"]["value"] == "上海市杨浦区"
    assert "人民法院提起诉讼" in f["jurisdiction_text"]["value"]
    assert "仲裁" not in f["jurisdiction_text"]["value"]


def test_unpicked_defaults_to_litigation_jurisdiction():
    # 确认单（八）第 1 题：既有诉讼又有仲裁、合同未选择时，先按诉讼，提示办案律师核对
    f = _dispute(_UNPICKED)
    assert f["court_district"]["value"] == "上海市杨浦区"
    assert DEFAULT_LITIGATION_NOTE in f["court_district"]["src"]
    assert "仲裁委员会" not in str(f.get("addressee", {}).get("value") or "")
    # 先按诉讼只用于判断：起诉状引用的条款原文照抄全文，不删掉仲裁选项
    assert _ARB in render_complaint(f)


@pytest.mark.parametrize(
    ("clause", "note"),
    [
        (_CLAUSE_17.format(pick="3"), PICK_UNLOCATED_NOTE),
        ("协商不成的，任何一方可向工程所在地法院起诉，也可向工程所在地仲裁委员会申请仲裁。", CHOICE_UNDETERMINED_NOTE),
    ],
)
def test_unsure_choice_note_also_on_jurisdiction(clause, note):
    # 定位不到选中项 / 判断不了是否已选：按仲裁写时，管辖（法院、管辖句）的出处也提示核对，不只文书类型
    f = _dispute(clause)
    assert f["court_district"]["value"] is None
    for key in ("court_district", "jurisdiction_text"):
        assert note in f[key]["src"] and "待核实" in f[key]["src"], key
