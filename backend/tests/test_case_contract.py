# 本案是哪份合同（#369）：合同编号怎么读、怎么与审批表核对。节点里的效果见 test_several_contracts.py。材料全部虚构。
import pytest

from app.services.case_contract import (
    approval_numbers,
    contract_numbers,
    normalize_contract_no,
    pick_case_contract,
    without_other_contracts,
)

BODY = "本页是合同正文，写明工程概况、承包范围和双方的权利义务，文字足够长。"


MENTION = "沟通说明：同项目买卖合同编号：XX9000051，已另行结清"


def _file(name: str, kind: str, *pages: str, scanned: bool = False, page_count: int | None = None) -> dict:
    return {
        "filename": name, "identified_type": kind, "is_scanned": scanned, "text": "\n\n".join(pages),
        "pages": [{"page": n, "text": t} for n, t in enumerate(pages, 1)], "page_count": page_count or len(pages),
    }


def _contract(name: str, head: str, **kw) -> dict:
    return _file(name, "合同", f"{head}\n{BODY}", **kw)


def _pick(approval: str, *heads: str):
    files = [_file("审批表.pdf", "审批表", approval), *(_contract(f"合同{i}.pdf", h) for i, h in enumerate(heads, 1))]
    return pick_case_contract(files)


@pytest.mark.parametrize("written", [
    "合同编号：XX9000050", "合同号:XX9000050", "合 同 编 号 ： XX 9000050", "合同编号\nXX9000050", "**合同编号：** XX9000050",
    "合同编号：ＸＸ９００００５０", "合同编号：xx9000050", "合同编号：XX9000050  签订日期：2024年5月6日", "合同编号：XX9000050____",
    "<table><tr><td>合同编号</td><td>XX9000050</td><td>签订地点</td></tr></table>", "| 合同编号 | XX9000050 | 台数 |",
    "合同编号：XX9000050 第1页 共6页", "合同编号：XX9000050　第 1 页", "合同编号：XX9000050\n-1-", "合同编号：XX9000050\n— 1 —",
])
def test_own_number_is_read_from_the_label(written):
    assert set(contract_numbers(_contract("合同.pdf", f"虚构小区电梯安装合同\n{written}"))) == {"XX9000050"}


@pytest.mark.parametrize("cited", [
    "本合同与合同编号：XX9000050 的买卖合同配套执行", "本合同与XX9000050号买卖合同配套", "（合同编号：XX9000050）",
    "合同编号：XX9000050的买卖合同项下设备", "合同编号：XX9000050，由双方另行签订", "本合同与\n合同编号：XX9000050\n的买卖合同配套",
    "合同编号：（待填写）", "合同编号：XX",
    "买卖合同编号：XX9000050",
])
def test_number_cited_in_the_text_is_not_its_own(cited):
    assert contract_numbers(_contract("合同.pdf", f"虚构小区电梯安装合同\n{cited}")) == {}


def test_only_the_first_pages_are_searched():
    f = _file("合同.pdf", "合同", BODY, BODY, BODY, "合同编号：XX9000050")
    assert contract_numbers(f) == {}


@pytest.mark.parametrize("a, b, same", [
    ("XX9000050-A", "ＸＸ９００００５０－Ａ", True), ("XX9000050-A", "xx9000050 — a", True), ("XX9000050-A", "XX9000050-\nA", True),
    ("XX9000050-A", "XX9000050", False), ("XX9000050-A", "XX9000050A", False), ("XX9000050", "XX9000O50", False),
])
def test_numbers_are_compared_whole(a, b, same):
    assert (normalize_contract_no(a) == normalize_contract_no(b)) is same


@pytest.mark.parametrize("wrapped", ["XX9000050-\nA", "XX9000050\n-A"])
def test_number_wrapped_at_the_dash_is_not_cut_short(wrapped):
    assert _pick("合同号\nXX9000050", f"合同编号：{wrapped}", "合同编号：XX9000051").unclear


@pytest.mark.parametrize("text, numbers", [
    ("合同号\nXX9000050\n合同总额\n200000", {"XX9000050"}),
    ("合同编号：XX9000050-虚构小区电梯安装", {"XX9000050"}),
    ("合同编号：XX9000050、XX9000051", {"XX9000050", "XX9000051"}),
    ("合同编号\nXX9000050\nXX9000051", {"XX9000050", "XX9000051"}),
    ("<table><tr><td>合同号</td><td>XX9000050</td></tr></table>", {"XX9000050"}),
    ("客户名称：虚构公司 合同号：XX9000050", {"XX9000050"}),
    # 沟通说明等正文里顺带提到的不收
    ("合同编号：XX9000050；沟通说明：买卖合同编号为XX9000051", {"XX9000050"}),
    ("沟通说明：同项目买卖合同编号：XX9000051，已另行结清", set()),
    ("合同编号：XX9000050补", {"XX9000050补"}),
    ("合同编号：\n客户名称：虚构公司", set()),
])
def test_approval_numbers(text, numbers):
    assert set(approval_numbers([_file("审批表.pdf", "审批表", text)])) == numbers


@pytest.mark.parametrize("approval, heads, case", [
    ("合同号 XX9000050", ("合同编号：XX9000051", "合同编号：XX9000050"), 1),
    ("合同号 XX9000050", (BODY, "合同编号：XX9000050"), 1),  # 另一份开头几页读全了，确实没写编号
    ("合同号 XX9000050、XX9000059", ("合同编号：XX9000051", "合同编号：XX9000050"), None),  # 51 可能是认错的 59
    ("合同号 XX9000050、XX9000059", (BODY, "合同编号：XX9000050"), None),
    ("合同号 XX9000050、XX9000051", ("合同编号：XX9000051", "合同编号：XX9000050"), None),
    ("合同号 XX9000050", ("合同编号：XX9000050", "合同编号：XX9000050"), None),
    ("合同号 XX9000050", ("合同编号：XX9000051", "合同编号：XX9000052"), None),
    ("合同号 XX9000050", ("合同编号：XX9000051", "合同编号：XX9000050-A"), None),
    ("合同号 XX9000050", ("合同编号：XX9000051", "合同编号：XX9000050\n合同编号：XX9000052"), None),
    ("合同总额 200000", ("合同编号：XX9000051", "合同编号：XX9000050"), None),
    # 正文提到另一份的编号：不影响认本案合同，也不能单独当依据
    (f"合同号 XX9000050\n{MENTION}", ("合同编号：XX9000051", "合同编号：XX9000050"), 1),
    (f"合同号 XX9000050\n{MENTION}", ("合同编号：XX9000051", "合同编号：XX9000056"), None),
    (f"合同号\n{MENTION}", ("合同编号：XX9000051", "合同编号：XX9000050"), None),
    # 两份各有自己的编号、互相引用
    ("合同号 XX9000050", ("合同编号：XX9000051\n与合同编号：XX9000050的安装合同配套", "合同编号：XX9000050\n（合同编号：XX9000051）"), 1),
    # 两份都没读到自己的编号，买卖合同另起一行引用安装合同
    ("合同号 XX9000050", ("编号：XX9000051\n配套安装合同\n合同编号：XX9000050", "安装合同编号：XX9000050"), None),
])
def test_pick(approval, heads, case):
    picked = _pick(approval, *heads)
    assert picked.case is (None if case is None else picked.contracts[case])
    assert bool(picked.why) is (case is None)


def test_two_approvals_with_different_numbers():
    approvals = [_file(f"审批表{n}.pdf", "审批表", f"合同号 XX900005{n}") for n in (0, 1)]
    contracts = [_contract(f"合同{n}.pdf", f"合同编号：XX900005{n}") for n in (0, 1)]
    assert pick_case_contract([*approvals, *contracts]).unclear


def test_unread_head_page_leaves_it_unclear():
    """另一份没读到编号、开头又没读全：它可能也对得上。"""
    case = _contract("甲.pdf", "合同编号：XX9000050")
    approval = _file("审批表.pdf", "审批表", "合同号 XX9000050")
    partly = _file("乙.pdf", "合同", BODY, scanned=True, page_count=3)
    picked = pick_case_contract([approval, case, partly])
    assert picked.unclear and "《乙.pdf》没读到合同编号，第2–3页识别出的文字很少或没有识别到" in picked.why


def test_cover_with_few_words_is_described_as_read():
    """封面识别过、只有几个字：不能说成没有识别。"""
    pages = ("买卖合同", BODY, BODY)
    files = [_file("审批表.pdf", "审批表", "合同号 XX9000050"), _contract("甲.pdf", "合同编号：XX9000050")]
    picked = pick_case_contract([*files, _file("乙.pdf", "合同", *pages, scanned=True)])
    assert "第1页识别出的文字很少或没有识别到" in picked.why


def test_single_contract_is_the_case_whatever_its_number():
    picked = _pick("合同号 XX9000050", "合同编号：XX9000051")
    assert picked.case is picked.contracts[0] and not picked.several


@pytest.mark.parametrize("scanned", [True, False])
def test_other_contracts_are_set_aside_only_next_to_a_scan(scanned):
    """有扫描件时，认准后其余合同都去掉，文字版的也去掉；几份都是文字版的由初次抽取自己选。"""
    approval = _file("审批表.pdf", "审批表", "合同号 XX9000050")
    case, other = _contract("甲.pdf", "合同编号：XX9000050"), _contract("乙.pdf", "合同编号：XX9000051")
    third = _contract("丙.pdf", "合同编号：XX9000052", scanned=scanned)
    names = [f["filename"] for f in without_other_contracts([approval, case, other, third])]
    assert names == (["审批表.pdf", "甲.pdf"] if scanned else ["审批表.pdf", "甲.pdf", "乙.pdf", "丙.pdf"])
