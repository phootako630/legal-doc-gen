# 本案是哪份合同（#369）：合同编号怎么读、怎么与审批表核对。节点里的效果见 test_several_contracts.py。材料全部虚构。
import pytest

from app.services.case_contract import (
    approval_numbers,
    case_files,
    contract_numbers,
    mark_case_contract,
    normalize_contract_no,
    pick_case_contract,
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
    assert _pick("合同号\nXX9000050", f"合同编号：{wrapped}", "合同编号：XX9000051").why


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
    # 只差「补」字的是两个编号；重复写的编号后面还要接着看（Codex 对 PR #411 的评审）
    ("合同号：XX9000050、XX9000050补", {"XX9000050", "XX9000050补"}),
    ("合同号：XX9000050补、XX9000050", {"XX9000050", "XX9000050补"}),
    ("合同号：XX9000050（买卖）、XX9000050补（买卖）", {"XX9000050", "XX9000050补"}),
    ("合同号：XX9000050、XX9000050、YY1234567", {"XX9000050", "YY1234567"}),
    ("合同编号：\n客户名称：虚构公司", set()),
])
def test_approval_numbers(text, numbers):
    assert set(approval_numbers([_file("审批表.pdf", "审批表", text)])) == numbers


@pytest.mark.parametrize("written", [
    # 后面的编号省略了字母（#403 合并后的评审）
    "XX9000050、9000051", "XX9000050、51", "XX9000050，9000051", "XX9000050；9000051", "XX9000050 和 9000051", "XX9000050～52",
    "XX9000050＋51", "XX9000050、9000051号", "XX9000050，51，6台", "\nXX9000050，\n9000051", "\nXX9000050\n9000051\n合同总额\n200000",
    # 编号后有括注或项目名
    "XX9000050（买卖）、XX9000051（安装）", "\nXX9000050（买卖）\nXX9000051（安装）", "XX9000050（买卖）、51（安装）",
    "XX9000050-虚构小区买卖、XX9000051-虚构小区安装", "\nXX9000050-虚构小区买卖\nXX9000051-虚构小区安装",
    "XX9000050-虚构小区及XX9000051-虚构园", "\nXX9000050-虚构小区\n9000051-虚构小区",
    "XX9000050-虚构和园1、2号楼\nXX9000051-虚构和园", "XX9000050&XX9000051", "XX9000050\\XX9000051",
    # 后面接着下一栏的栏名（以下 PR #411 第 1 轮评审）
    "XX9000050、9000051\n台数 6", "XX9000050、9000051\n日期 2024-05-06", "\nXX9000050\n9000051\n台数\n6", "XX9000050、51 台数 6",
    "XX9000050、9000051\n日立电梯", "XX9000050、9000051\n部门 法务", "XX9000050、9000051 台州", "XX9000050、9000051 楼盘",
    # 两个编号之间隔着字、序号、另起一行的括注或页码
    "XX9000050 买卖\nXX9000051 安装", "XX9000050 买卖\n9000051 安装", "XX9000050\n（买卖）\nXX9000051\n（安装）", "XX9000050、安装XX9000051",
    "XX9000050\n安装合同：XX9000051", "XX9000050\n2、XX9000051", "XX9000050【买卖】、XX9000051【安装】", "XX9000050 买卖；XX9000051 安装",
    "XX9000050-虚构小区电梯设备\n采购\nXX9000051-虚构小区", "XX9000050、 XX 9000051", "XX9000050\n第1页\nXX9000051",
])
def test_several_numbers_in_the_approval_are_all_noticed(written):
    """漏读后面的编号时，会悄悄认定第一份就是本案合同。"""
    picked = _pick(f"合同号：{written}", "合同编号：XX9000050", "合同编号：XX9000051")
    assert picked.case is None and picked.why == "审批表写了几个合同编号"


@pytest.mark.parametrize("a, b, gap", [
    ("9000050", "9000051", "、"), ("9000050", "9000051", " 买卖\n"), ("XX-AZ-9000050", "XX-AZ-9000051", "、"),
    ("XX/AZ9000050", "XX/AZ9000051", "、"), ("XX(2024)050", "XX(2024)051", "、"), ("2024-05-001", "2024-05-002", "、"),
    ("XX9000050-虚构小区", "YY12345678-虚构园", "\n"), ("XX9000050", "YY9000050", "、"), ("XX9000050", "XX9000050-A", "、"),
])
def test_other_kinds_of_numbers_are_all_noticed(a, b, gap):
    heads = [f"合同编号：{no.removesuffix('-虚构小区').removesuffix('-虚构园')}" for no in (a, b)]
    assert _pick(f"合同号：{a}{gap}{b}", *heads).why == "审批表写了几个合同编号"


@pytest.mark.parametrize("written", [
    "\nXX9000050\n200000\n6", "\nXX9000050\n1,200,000.00", "\nXX9000050\n2024-05-06", "\nXX9000050\n2024年5月6日", "XX9000050\n1200000元",
    "XX9000050\n13800000050", "XX9000050，6台", "XX9000050，200000元", "XX9000050，2024年5月6日签订", "XX9000050，2024-05-06",
    "XX9000050（安装）\n合同总额\n200000", "XX9000050-虚构小区1、2号楼", "XX9000050-虚构小区1、2、3号楼\n合同总额\n200000",
    "XX9000050-虚构小区A1、A2栋", "XX9000050-虚构小区1#、2#楼", "XX9000050-虚构小区；沟通说明：买卖合同编号为XX9000051",
    "XX9000050-虚构小区 合同总额 1200000 已付 200000", "XX9000050-虚构小区 流程编号 SP20240506001", "XX9000050-虚构小区 型号 TKJ1000/1.75",
    "XX9000050，6部电梯", "XX9000050，3号楼", "XX9000050，6 台", "XX9000050，3 号楼", "XX9000050，3号 楼", "XX9000050，2024 年5月6日签订", "XX9000050，200000 元", "XX9000050\n流程名称：XX9000050虚构小区诉讼审批表",
    "XX9000050-虚构小区\nXX9000050虚构小区诉讼审批表", "XX9000050\n合同分类\n工程合同\n流程编号 SS2099-000154",
])
def test_amounts_dates_and_buildings_are_not_numbers(written):
    """合同号后面的总额、台数、日期、电话和项目名里的楼号：不影响认本案合同。"""
    assert _pick(f"合同号：{written}", "合同编号：XX9000051", "合同编号：XX9000050").case["filename"] == "合同2.pdf"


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
    assert (picked.case or {}).get("filename") == (None if case is None else f"合同{case + 1}.pdf")
    assert bool(picked.why) is (case is None)


def test_two_approvals_with_different_numbers():
    approvals = [_file(f"审批表{n}.pdf", "审批表", f"合同号 XX900005{n}") for n in (0, 1)]
    contracts = [_contract(f"合同{n}.pdf", f"合同编号：XX900005{n}") for n in (0, 1)]
    assert pick_case_contract([*approvals, *contracts]).why == "审批表写了几个合同编号"


def test_unread_head_page_leaves_it_unclear():
    """另一份没读到编号、开头又没读全：它可能也对得上。"""
    case = _contract("甲.pdf", "合同编号：XX9000050")
    approval = _file("审批表.pdf", "审批表", "合同号 XX9000050")
    partly = _file("乙.pdf", "合同", BODY, scanned=True, page_count=3)
    picked = pick_case_contract([approval, case, partly])
    assert picked.case is None and picked.why == "《乙.pdf》没读到合同编号，第2–3页没有识别到"


def test_cover_with_few_words_is_described_as_read():
    """封面识别过、只有几个字：不能说成没有识别。"""
    pages = ("买卖合同", BODY, BODY)
    files = [_file("审批表.pdf", "审批表", "合同号 XX9000050"), _contract("甲.pdf", "合同编号：XX9000050")]
    picked = pick_case_contract([*files, _file("乙.pdf", "合同", *pages, scanned=True)])
    assert picked.why == "《乙.pdf》没读到合同编号，第1页识别出的文字很少"


def test_single_contract_is_the_case_whatever_its_number():
    picked = _pick("合同号 XX9000050", "合同编号：XX9000051")
    assert picked.case["filename"] == "合同1.pdf" and not picked.why


def test_other_contracts_are_set_aside():
    """认准后其余合同都去掉，文字版的也去掉。"""
    case, other = _contract("甲.pdf", "合同编号：XX9000050"), _contract("乙.pdf", "合同编号：XX9000051")
    files = [_file("审批表.pdf", "审批表", "合同号 XX9000050"), case, other, _contract("丙.pdf", "合同编号：XX9000052", scanned=True)]
    mark_case_contract(files)
    assert [f["filename"] for f in case_files(files)] == ["审批表.pdf", "甲.pdf"] and case_files(files)[1] is case


def test_files_are_unchanged_when_nothing_was_marked():
    """只有一份合同、几份都是文字版，以及升级前停在断点的案件：原样返回。"""
    files = [_contract("甲.pdf", "合同编号：XX9000051", scanned=True), _contract("乙.pdf", "合同编号：XX9000052", scanned=True)]
    assert all(a is b for a, b in zip(case_files(files), files, strict=True))


def test_scans_keep_only_their_names_when_unclear():
    """认不准：扫描合同（含部分页有文字层的）只留名字，文字版合同照给，战略合同不给。"""
    text, scan = _contract("甲.pdf", "合同编号：XX9000051"), _contract("乙.pdf", "合同编号：XX9000052", scanned=True)
    files = [_file("审批表.pdf", "审批表", "合同号 XX9000050"), text, scan, _file("战略.pdf", "战略合同", BODY)]
    mark_case_contract(files)
    _, kept, blank = case_files(files)
    assert kept is text and blank["filename"] == "乙.pdf" and not blank["text"] and not blank["pages"]
    assert BODY in scan["text"]  # 原材料不动，材料面板照样能看
