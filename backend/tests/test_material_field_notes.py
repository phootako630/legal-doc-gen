# 审核工作区 S6（#256）：材料定位带出画框说明（命中处数、没画框的原因分类，不含取值）、派生字段、多份材料同等命中的
# 候选材料。画框规则本身见 test_material_highlight.py（#252），这里只看随定位返回的说明。
# 材料、编号均为虚构；PDF 由 test_material_highlight 的 _material_pdf 现场生成：第 1 页扫描页、第 2 页文字页、
# 第 3 页带扫描文字层的扫描页。
import asyncio
import json
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from app import config
from app.agent import nodes as nodes_mod
from app.agent import runner
from app.agent.state import DerivedLocation
from app.services import file_store, run_log
from app.services.derived_fields import _DERIVERS, DERIVED_SOURCES, derived_source
from app.services.lawyer_source import is_lawyer_confirmed
from app.services.material_location import _derived_page, _page_within, material_ref
from tests.test_material_highlight import (
    _CONTRACT_NO,
    _EVENT_KEYS,
    _SCAN,
    _SITE,
    _case,
    _close_to,
    _fields,
    _highlight_events,
    _line_box,
    _material_pdf,
    _start_case,
    _strip_literal_flag,
    _text_page_layer,
)

# 画框说明只有这几项：命中处数与没画框的原因分类，不带取值
_LOCATION_KEYS = {"material", "page", "reason", "boxes", "hits", "no_box"}


def _notes(loc: dict) -> tuple[int, str | None]:
    return loc["hits"], loc["no_box"]


def test_located_fields_carry_hit_count_and_no_box_reason(monkeypatch):
    # 一个字段一种情形：逐字命中一处（有框、不说原因）、同页命中两处（全部框出，hits 为 2）、日期按等价命中
    # （原文写法不同，只跳页）、扫描页（只跳页）
    body = _case(
        monkeypatch,
        contract_party_a={"value": "虚构梧桐", "src": f"《{_SCAN}》第2页"},
        contract_sign_date={"value": "2026-08-15", "src": f"《{_SCAN}》第2页"},
        project_site={"value": _SITE, "src": f"《{_SCAN}》第3页"},
    )
    locs = body["material_locations"]
    assert _notes(locs["contract_no"]) == (1, None)
    assert len(locs["contract_no"]["boxes"]) == 1
    assert _notes(locs["contract_party_a"]) == (2, None)
    assert len(locs["contract_party_a"]["boxes"]) == 2
    assert _notes(locs["contract_sign_date"]) == (0, "equivalent")
    assert locs["contract_sign_date"]["boxes"] == []
    assert _notes(locs["project_site"]) == (0, "scanned")
    assert locs["project_site"]["boxes"] == []
    # 只给分类和计数：定位里没有新的键，也不含取值
    for key in ("contract_no", "contract_party_a", "contract_sign_date", "project_site"):
        assert set(locs[key]) == _LOCATION_KEYS
    dumped = json.dumps(locs, ensure_ascii=False)
    for secret in (_CONTRACT_NO, "虚构梧桐", "2026-08-15", "2026年8月15日", _SITE):
        assert secret not in dumped


def test_text_page_field_without_coordinates_says_position_not_marked(monkeypatch):
    # 字面命中、文字层里却搜不到坐标（锚定比的是 OCR 文字，OCR 把 0 认成 O）：只跳页，原因 no_coords
    misread = _CONTRACT_NO.replace("20260815", "2026O815")
    body = _case(
        monkeypatch,
        text_page=lambda layer: layer.replace(_CONTRACT_NO, misread),
        contract_no={"value": misread, "src": f"《{_SCAN}》第2页"},
    )
    loc = body["material_locations"]["contract_no"]
    assert loc["boxes"] == [] and _notes(loc) == (0, "no_coords")


def test_field_from_before_upgrade_counts_as_position_not_marked(monkeypatch):
    # 升级前的字段没记 anchor_literal，说不清是不是等价命中：与搜不中一样说「未能标出位置」
    anchored = nodes_mod.enrich_provenance

    def enrich_like_before(fields, files):
        anchored(fields, files)
        _strip_literal_flag(fields)

    monkeypatch.setattr(nodes_mod, "enrich_provenance", enrich_like_before)
    loc = _case(monkeypatch)["material_locations"]["contract_no"]
    assert loc["boxes"] == [] and _notes(loc) == (0, "no_coords")


def test_derived_fields_get_a_derived_location_without_page(monkeypatch):
    # 派生字段的出处没沿用上游的材料与页码：不跳页，定位只有 reason 与值从哪来（source），材料面板按来源提示在预览页
    # 核对（PR #314 维护者决定第 1 点）
    body = _case(monkeypatch)
    derived = {
        k
        for k, node in body["extracted_fields"].items()
        if isinstance(node, dict)
        and node.get("derived")
        and not is_lawyer_confirmed(node)
        and node.get("page") is None
    }
    assert derived, "虚构案件应推出至少一个派生字段"
    for key in derived:
        assert body["material_locations"][key] == {
            "reason": "derived",
            "source": derived_source(key),
        }
    # 虚构案件里推出的派生字段至少有按规则推出的与律师给定的原告电话两类
    assert body["material_locations"]["document_kind"]["source"] == "rule"
    assert body["material_locations"]["plaintiff_phone"]["source"] == "lawyer_fixed"


def test_derived_field_citing_a_viewable_page_jumps_there(monkeypatch):
    # 被告名称以合同盖章页甲方为准，出处沿用甲方的「《合同》第2页」并带页码：材料面板跳到这一页（只跳页、不画框：
    # 派生值不一定与原文逐字相同），仍带值从哪来，面板注明按规则取自这里
    body = _case(monkeypatch, contract_party_a={"value": "虚构梧桐", "src": f"《{_SCAN}》第2页"})
    node = body["extracted_fields"]["defendant_name"]
    assert node["derived"] and node["page"] == 2 and node["src"].startswith(f"《{_SCAN}》第2页")
    loc = body["material_locations"]["defendant_name"]
    assert loc["reason"] == "derived" and loc["source"] == "rule"
    assert loc["page"] == 2
    assert loc["material"] == body["material_locations"]["contract_no"]["material"]
    assert set(loc) == {"reason", "source", "material", "page"}  # 不画框
    # 不含取值
    assert "虚构梧桐" not in json.dumps(loc, ensure_ascii=False)


def test_derived_field_citing_seal_page_without_page_number_jumps_to_anchored_page(monkeypatch):
    # 生产案件里合同甲方的出处常写「《合同》签章页」不写页码：经抽取锚定、派生、定位整条链，被告名称的出处只沿用
    # 文件名（「《合同》；按律师规则……」），页码是甲方回原文锚定命中的页，材料面板照样跳到这一页
    body = _case(monkeypatch, contract_party_a={"value": "虚构梧桐", "src": f"《{_SCAN}》签章页"})
    upstream = body["extracted_fields"]["contract_party_a"]
    node = body["extracted_fields"]["defendant_name"]
    # 「虚构梧桐」在第 2 页（甲方）和第 3 页（项目名称「虚构梧桐花园……」）都出现、两页都没有盖章字样：出处写签章页
    # 没写页码，取命中的最后一页（#353）
    assert upstream["page"] == 3
    assert node["derived"] and node["page"] == upstream["page"] and node["src"].startswith(f"《{_SCAN}》；")
    loc = body["material_locations"]["defendant_name"]
    assert loc["reason"] == "derived" and loc["source"] == "rule"
    assert loc["page"] == upstream["page"]
    assert loc["material"] == body["material_locations"]["contract_no"]["material"]
    # 出处没写页码：注明这一页是值在材料中出现的页，材料面板据此提示不一定是出处所说的位置（如盖章页）
    assert loc["page_from_anchor"] is True
    assert set(loc) == {"reason", "source", "material", "page", "page_from_anchor"}
    assert "虚构梧桐" not in json.dumps(loc, ensure_ascii=False)


def test_derived_field_does_not_jump_after_lawyer_changed_upstream_value(monkeypatch):
    # 律师在冲突断点改了合同甲方（nodes._apply_decisions 只改 value / src，锚定页码留着）：派生的被告名称沿用的是
    # 律师给的值，出处不再写材料，即使节点上还带着旧页码，材料面板也不跳到那一页，只按来源提示
    conflict = {
        "paid_amount": {"value": 638667.2, "src": "《虚构审批表.pdf》"},
        "unpaid_amount": {"value": 256266.8, "src": "《虚构审批表.pdf》"},
    }
    run_id = _start_case(
        monkeypatch,
        _fields(contract_party_a={"value": "虚构梧桐", "src": f"《{_SCAN}》签章页"}, **conflict),
    )
    asyncio.run(
        runner.run_resume(
            run_id, {"total_amount": 894934, "contract_party_a": "虚构律师改过公司"}, "lawyer01"
        )
    )
    body = _case(monkeypatch, run_id=run_id)
    upstream = body["extracted_fields"]["contract_party_a"]
    assert upstream["src"] == "律师确认修改" and isinstance(upstream["page"], int)  # 旧的锚定页码还在
    node = body["extracted_fields"]["defendant_name"]
    assert node["derived"] and node["value"] == "虚构律师改过公司" and node["page"] == upstream["page"]
    assert body["material_locations"]["defendant_name"] == {"reason": "derived", "source": "rule"}


def test_derived_page_needs_a_viewable_material_and_a_matching_page():
    # 出处写的页与页码一致、材料能查看、页码在页数之内才给页；其余照旧只提示（不跳到对不上的页）
    files = [
        {"filename": _SCAN, "file_id": "f1", "is_scanned": True, "page_count": 3},
        {"filename": "虚构文字版合同.pdf", "file_id": None, "page_count": 3},
    ]
    ok = _derived_page("r1", {"page": 2, "src": f"《{_SCAN}》第2页；按律师规则"}, files)
    assert ok == {"material": material_ref("r1", "f1"), "page": 2}
    for node in (
        {"page": None, "src": f"《{_SCAN}》第2页；按律师规则"},  # 上游没有页码
        {"page": 3, "src": f"《{_SCAN}》第2页；按律师规则"},  # 页码与出处对不上
        {"page": 5, "src": f"《{_SCAN}》第5页；按律师规则"},  # 超出页数
        {"page": 2, "src": "《虚构文字版合同.pdf》第2页；按律师规则"},  # 没暂存、打不开
        {"page": 2, "src": "《不在本案的合同.pdf》第2页；按律师规则"},
        {"page": 2, "src": "按律师规则：以合同盖章页甲方为准"},  # 出处没写材料
    ):
        assert _derived_page("r1", node, files) == {}, node
    # 页数没记下（分析请求曾漏传 page_count，状态里是 0）：页码来自锚定命中的页，照样给
    unknown = [{**files[0], "page_count": 0}]
    assert _derived_page("r1", {"page": 2, "src": f"《{_SCAN}》第2页"}, unknown)["page"] == 2
    twins = [*files, {"filename": _SCAN, "file_id": "f2", "is_scanned": True, "page_count": 3}]
    assert _derived_page("r1", {"page": 2, "src": f"《{_SCAN}》第2页"}, twins) == {}  # 同名分不清


def test_derived_page_uses_anchored_page_when_src_names_no_page():
    # 上游出处常写「《合同》签章页」不写「第N页」（生产案件的合同甲方 / 乙方），派生出处只沿用文件名（_CITE_RE
    # 去掉「签章页」），页码来自回原文锚定命中的页：锚定命中时出处的文件名已改成命中的那份
    # （extraction._with_verified_source），页码与文件对得上，照样跳页
    files = [{"filename": _SCAN, "file_id": "f1", "is_scanned": True, "page_count": 3}]
    for src in (
        f"《{_SCAN}》；按律师规则：以合同盖章页甲方 / 买方名称为准",
        f"《{_SCAN}》；按律师规则：以合同盖章页甲方 / 买方名称为准（合同为扫描件，OCR识别，请核实）",
    ):
        assert _derived_page("r1", {"page": 1, "src": src}, files) == {
            "material": material_ref("r1", "f1"),
            "page": 1,
            "page_from_anchor": True,  # 出处没写页码，页是值在材料中出现的页
        }
    # 没有锚定页、出处写的页与锚定页对不上、超出页数的仍不给
    for node in (
        {"page": None, "src": f"《{_SCAN}》；按律师规则"},
        {"page": 3, "src": f"《{_SCAN}》第2页；按律师规则"},
        {"page": 5, "src": f"《{_SCAN}》；按律师规则"},
    ):
        assert _derived_page("r1", node, files) == {}, node


def test_derived_page_skips_src_naming_no_material_even_with_unnamed_file():
    # 律师在断点改过上游值：出处是「律师确认修改」、没写材料，节点仍带原来的页码；即使有一份能查看的材料没记下
    # 文件名（filename 为空或缺），也不能当成出处写的那份去跳页
    files = [
        {"filename": "", "file_id": "f1", "is_scanned": True, "page_count": 3},
        {"file_id": "f2", "is_scanned": True, "page_count": 3},
    ]
    for unnamed in files:
        assert _derived_page("r1", {"page": 2, "src": "律师确认修改"}, [unnamed]) == {}, unnamed


def test_derived_location_outputs_page_from_anchor_only_with_a_page():
    # page_from_anchor 只在出处没写页码、按锚定页跳页时输出；出处写了页码（老格式）、或没有页可跳时都不输出
    ref = material_ref("r1", "f1")
    cited = DerivedLocation(material=ref, page=2).model_dump()
    assert cited == {"reason": "derived", "source": "rule", "material": ref, "page": 2}
    anchored = DerivedLocation(material=ref, page=2, page_from_anchor=True).model_dump()
    assert anchored == {**cited, "page_from_anchor": True}
    for loc in (DerivedLocation(page_from_anchor=True), DerivedLocation(material=ref, page_from_anchor=True)):
        assert loc.model_dump() == {"reason": "derived", "source": "rule"}


def test_page_within_trusts_unknown_page_count_only_for_anchored_pages():
    # 页码在页数之内才算；页数没记下（0）时，锚定命中的页（派生、多份同等命中）照样给，模型写的页（原文未找到）不给
    known, unknown = {"page_count": 3}, {"page_count": 0}
    for trust in (True, False):
        assert _page_within(known, 3, trust_unknown_count=trust)
        assert not _page_within(known, 4, trust_unknown_count=trust)
        assert not _page_within(known, 0, trust_unknown_count=trust)
        assert not _page_within(known, None, trust_unknown_count=trust)
    assert _page_within(unknown, 9, trust_unknown_count=True)
    assert not _page_within(unknown, 1, trust_unknown_count=False)


def test_derived_source_classifies_each_kind_of_derived_field():
    # 每一类各举一例（来源依据见 derived_fields 文件头与 docs/agents/complaint-rules.md）
    # 原告信息表：信用代码、负责人、住址（确认单第 7 题，「原告信息表」一节）
    for key in ("plaintiff_credit_code", "plaintiff_person_in_charge", "plaintiff_address"):
        assert derived_source(key) == "plaintiff_table"
    # 律师给定的固定值：原告电话（确认单第 7 题「电话一律用律师给定的固定号码」）
    assert derived_source("plaintiff_phone") == "lawyer_fixed"
    # 按规则推出：违约金、起算日、管辖法院等
    for key in ("penalty_amount", "penalty_start_date", "court_district", "jurisdiction_text"):
        assert derived_source(key) == "rule"


def test_every_derived_field_has_a_source():
    # 新加派生字段时必须归类，不靠默认值混过去：派生表里的每个字段都在来源表里，来源表也没有多余的字段
    assert {key for key, _, _ in _DERIVERS} == set(DERIVED_SOURCES)
    assert set(DERIVED_SOURCES.values()) <= {"rule", "plaintiff_table", "lawyer_fixed"}


def test_lawyer_confirmed_plaintiff_table_field_gets_no_derived_location():
    # 律师改过的派生字段（出处以「律师」开头）不再按派生说明，与原有口径一致
    from app.services import material_location

    node = {"value": "虚构信用代码", "src": "律师人工确认修改", "derived": True}
    out = material_location.locate_noted_fields("r" * 32, {"plaintiff_credit_code": node}, [], [], set())
    assert out == {}


_FIRST = "虚构甲方安装合同.pdf"
_SECOND = "虚构乙方安装合同.pdf"
_WORD = "虚构补充协议.docx"


def _same_hit_case(monkeypatch) -> dict:
    """
    合同编号同时出现在两份扫描件的文字页和一份 Word 里：锚定同等命中三份，出处写的是第二份扫描件，
    系统按出处选了它（source_file 为 None，三份都在 source_candidates）。
    """
    pdf = _material_pdf()

    def scan(name: str) -> dict:
        # 「未知」类型的扫描件：agent 不会对它按需 OCR，测试不发外部请求
        return {
            "filename": name,
            "identified_type": "未知",
            "text": "",
            "is_scanned": True,
            "page_count": 3,
            "pages": [
                {"page": 1, "text": "虚构安装合同（封面）"},
                {"page": 2, "text": _text_page_layer(pdf)},
                {"page": 3, "text": f"项目名称：{_SITE}"},
            ],
            "file_id": file_store.put(pdf),
        }

    files = [
        scan(_FIRST),
        scan(_SECOND),
        {
            "filename": _WORD,
            "identified_type": "未知",
            "text": f"合同编号：{_CONTRACT_NO}",
            "pages": [{"page": 1, "text": f"合同编号：{_CONTRACT_NO}"}],
            "file_id": None,
        },
    ]
    fields = {"contract_no": {"value": _CONTRACT_NO, "src": f"《{_SECOND}》第2页"}}
    report = "虚构校验报告---HIGHLIGHT---虚构高亮列表"
    monkeypatch.setattr(nodes_mod, "chat", AsyncMock(side_effect=[fields, report]))
    run_id = asyncio.run(runner.run_analyze(files, True, owner="lawyer01")).run_id
    return _case(monkeypatch, run_id=run_id)


def test_value_hit_equally_in_several_materials_lists_every_candidate(monkeypatch):
    body = _same_hit_case(monkeypatch)
    node = body["extracted_fields"]["contract_no"]
    assert node["source_file"] is None
    assert set(node["source_candidates"]) == {_FIRST, _SECOND, _WORD}
    loc = body["material_locations"]["contract_no"]
    assert loc["reason"] == "same_hit"
    chosen, other, word = loc["candidates"]
    # 第一份是出处写的那份（系统所选），其余按上传顺序；Word 显示解析文字并标出位置（#247）
    assert (chosen["name"], other["name"], word["name"]) == (_SECOND, _FIRST, _WORD)
    assert (chosen["chosen"], other["chosen"]) == (True, False)
    start = len("合同编号：")
    assert word["material"] and word["page"] == 1 and word["chosen"] is False
    assert word["word"] == {
        "mark": {"start": start, "end": start + len(_CONTRACT_NO)},
        "others": 0,
        "unmarked": None,
    }
    assert (word["boxes"], word["hits"], word["no_box"]) == ([], 0, None)
    for cand in (chosen, other):
        assert cand["material"] and cand["page"] == 2 and _notes(cand) == (1, None)
        (box,) = cand["boxes"]
        assert _close_to(box, _line_box(1, "合同编号：", _CONTRACT_NO)), box
    assert chosen["material"] != other["material"]
    # 内部用的命中片段不进响应，也不含取值
    assert _CONTRACT_NO not in json.dumps(loc, ensure_ascii=False)
    # 每份候选在文字页上各记一条画框日志：字段 key、第几份、页码、结果、命中处数，不记取值、文件名
    events = [e for e in _highlight_events() if e["field"] == "contract_no"]
    # Word 候选（#247）同一事件记一条，material 为 word、结果为 marked；分析交付时与取案件时各算一次定位，各记一组
    assert sorted((e["candidate"], e["result"], e["hits"]) for e in events) == sorted(
        [(0, "boxed", 1), (1, "boxed", 1), (2, "marked", 1)] * 2
    )
    for e in events:
        assert set(e) <= _EVENT_KEYS | {"candidate", "material"}
    raw = Path(run_log.RUN_LOG_PATH).read_text(encoding="utf-8")
    lines = "\n".join(line for line in raw.splitlines() if '"material_highlight"' in line)
    for secret in (_CONTRACT_NO, "虚构甲方", "虚构乙方", ".pdf"):
        assert secret not in lines


def test_same_hit_without_cited_material_marks_none_as_chosen(monkeypatch):
    # 出处里没写材料名（如只写「合同首页」），认不出系统选的是哪一份：没有一份标「系统所选」，
    # 免得按上传顺序排第一的那份被当成系统选的
    from app.services import material_location

    node = {
        "value": _CONTRACT_NO,
        "src": "合同首页",
        "verified": True,
        "source_file": None,
        "source_candidates": [_FIRST, _SECOND],
        "page": 2,
    }
    files = [{"filename": _FIRST}, {"filename": _SECOND}]
    out = material_location.locate_noted_fields("r" * 32, {"contract_no": node}, files, [], set())
    assert [c["chosen"] for c in out["contract_no"]["candidates"]] == [False, False]


_PARTY_A = "虚构梧桐电梯工程有限公司"
_SALE = "虚构买卖合同.pdf"
_INSTALL = "虚构安装合同.pdf"
_NOTICE = "虚构工程联系单.pdf"


def _party_a_same_hit_case(monkeypatch, src: str) -> dict:
    """
    合同甲方名称同时写在买卖合同第 1 页与安装合同第 3 页（上传顺序：买卖合同、安装合同、工程联系单），
    模型给的出处是 src。三份都是暂存了的扫描件，材料面板能查看。
    """
    pdf = _material_pdf()

    def scan(name: str, texts: list[str]) -> dict:
        # 「未知」类型的扫描件：agent 不会对它按需 OCR，测试不发外部请求
        return {
            "filename": name,
            "identified_type": "未知",
            "text": "",
            "is_scanned": True,
            "page_count": 3,
            "pages": [{"page": i, "text": t} for i, t in enumerate(texts, start=1)],
            "file_id": file_store.put(pdf),
        }

    files = [
        scan(_SALE, [f"买方：{_PARTY_A}", "价格表", "签章页"]),
        scan(_INSTALL, ["虚构安装合同（封面）", "安装范围", f"甲方：{_PARTY_A}"]),
        scan(_NOTICE, ["工程联系单 无名称", "附图", "签收"]),
    ]
    fields = {"contract_party_a": {"value": _PARTY_A, "src": src}}
    report = "虚构校验报告---HIGHLIGHT---虚构高亮列表"
    monkeypatch.setattr(nodes_mod, "chat", AsyncMock(side_effect=[fields, report]))
    run_id = asyncio.run(runner.run_analyze(files, True, owner="lawyer01")).run_id
    return _case(monkeypatch, run_id=run_id)


@pytest.mark.parametrize("src", [f"《{_NOTICE}》第1页", "合同盖章页"])
def test_derived_field_lists_candidates_when_upstream_picked_by_upload_order(monkeypatch, src):
    # #354：模型写的出处不在同等命中的候选里（写成联系单），或没写文件（只写「合同盖章页」）：锚定按上传顺序把出处
    # 写成买卖合同。合同甲方的候选里没有一份标「系统所选」；被告名称沿用甲方的出处，但材料面板不跳到买卖合同，
    # 同样列出两份候选让律师逐份切换，并注明值是按规则推出的
    body = _party_a_same_hit_case(monkeypatch, src)
    upstream = body["extracted_fields"]["contract_party_a"]
    assert upstream["src"].startswith(f"《{_SALE}》") and upstream["source_file"] is None
    loc = body["material_locations"]["contract_party_a"]
    assert loc["reason"] == "same_hit" and "source" not in loc
    assert [(c["name"], c["chosen"], c["page"]) for c in loc["candidates"]] == [
        (_SALE, False, 1),
        (_INSTALL, False, 3),
    ]
    assert all(c["material"] for c in loc["candidates"])
    node = body["extracted_fields"]["defendant_name"]
    assert node["derived"] and node["src"].startswith(f"《{_SALE}》") and node["page"] == 1
    assert body["material_locations"]["defendant_name"] == {**loc, "source": "rule"}
    assert _PARTY_A not in json.dumps(body["material_locations"]["defendant_name"], ensure_ascii=False)


def _two_contracts_case(monkeypatch, src: str) -> tuple[dict, int]:
    """
    两份文字版「合同」都在甲方处写着名称（买卖合同第 1 页、安装合同第 3 页），另有文字版战略合同与工程联系单。没读到条款，
    按需读取去读战略合同，读完再锚定一次（#397 评审 Spec 2：走到 _resolve_party 的合同分组和第二次锚定）。
    暂存开关打开，文字版 PDF 能在材料面板查看。返回案件与锚定次数。
    """
    pdf = _material_pdf()
    monkeypatch.setattr(config, "TEXT_PDF_STAGING_ENABLED", True)

    def text_pdf(name: str, kind: str, texts: list[str]) -> dict:
        pages = [{"page": i, "text": t} for i, t in enumerate(texts, start=1)]
        return {
            "filename": name,
            "identified_type": kind,
            "text": "\n\n".join(texts),
            "is_scanned": False,
            "page_count": len(pages),
            "pages": pages,
            "file_id": file_store.put(pdf),
        }

    files = [
        text_pdf(_SALE, "合同", [f"买方：{_PARTY_A}", "价格表", "签章页"]),
        text_pdf(_INSTALL, "合同", ["虚构安装合同（封面）", "安装范围", f"甲方：{_PARTY_A}"]),
        text_pdf("虚构战略合作协议.pdf", "战略合同", ["战略合作协议 第九条 争议提交虚构仲裁委员会仲裁"]),
        text_pdf(_NOTICE, "未知", ["工程联系单 无名称", "附图", "签收"]),
    ]
    anchorings = []
    real_enrich = nodes_mod.enrich_provenance

    def counted(fields: dict, anchored: list[dict]) -> None:
        anchorings.append(len(anchored))
        real_enrich(fields, anchored)

    monkeypatch.setattr(nodes_mod, "enrich_provenance", counted)
    monkeypatch.setattr(nodes_mod, "_extract_clauses", AsyncMock(return_value={}))
    fields = {"contract_party_a": {"value": _PARTY_A, "src": src}}
    report = "虚构校验报告---HIGHLIGHT---虚构高亮列表"
    monkeypatch.setattr(nodes_mod, "chat", AsyncMock(side_effect=[fields, report]))
    run_id = asyncio.run(runner.run_analyze(files, True, owner="lawyer01")).run_id
    return _case(monkeypatch, run_id=run_id), len(anchorings)


def test_two_contracts_same_hit_through_the_whole_chain(monkeypatch):
    # 模型写的联系单没有这个名称：两次锚定后，合同甲方仍同等命中两份合同，都不标「系统所选」；被告名称按上游列出候选
    body, anchorings = _two_contracts_case(monkeypatch, f"《{_NOTICE}》第1页")
    assert anchorings == 2
    upstream = body["extracted_fields"]["contract_party_a"]
    assert upstream["src"].startswith(f"《{_SALE}》") and upstream["source_file"] is None
    loc = body["material_locations"]["contract_party_a"]
    assert [(c["name"], c["chosen"], c["page"]) for c in loc["candidates"]] == [(_SALE, False, 1), (_INSTALL, False, 3)]
    assert body["material_locations"]["defendant_name"] == {**loc, "source": "rule"}


def test_contract_cited_correctly_through_the_whole_chain(monkeypatch):
    # 正常情况：出处写对了安装合同，两次锚定都只在它里面核对（#384），不同等命中；被告名称跳到安装合同第 3 页
    body, anchorings = _two_contracts_case(monkeypatch, f"《{_INSTALL}》第3页甲方")
    assert anchorings == 2
    upstream = body["extracted_fields"]["contract_party_a"]
    assert (upstream["source_file"], upstream["source_candidates"], upstream["page"]) == (_INSTALL, [_INSTALL], 3)
    assert body["material_locations"]["contract_party_a"]["reason"] == "normal"
    loc = body["material_locations"]["defendant_name"]
    assert (loc["reason"], loc["source"], loc["page"]) == ("derived", "rule", 3) and loc["material"]


def test_model_cited_scan_read_on_demand_is_chosen_without_changing_src(monkeypatch):
    # 整条链（PR #434 评审 Spec 建议 3）：模型写合同编号出自扫描合同第 2 页，抽取时扫描合同还没识别，只有文字版审批表命中，
    # 出处改写成审批表；按需 OCR 读出扫描合同后再锚定，两份同等命中。维护者决定（选 A）：出处与状态不变（仍是文字版审批表、
    # 不标待核实），材料面板候选里扫描合同排第一、标「抽取时所写」（cited_at_extraction，不是「系统所选」），页码按模型写的第 2 页
    from app.services.complaint_renderer import _uncertain_src

    scan_name, approval = "虚构扫描安装合同.pdf", "虚构诉讼审批表.pdf"
    pages = {1: "虚构安装合同（封面）", 2: f"合同编号：{_CONTRACT_NO}", 3: f"甲方（盖章）：{_PARTY_A}"}
    monkeypatch.setattr(nodes_mod, "ocr_page", AsyncMock(side_effect=lambda _pdf, n: pages.get(n, "")))
    monkeypatch.setattr(nodes_mod, "_extract_clauses", AsyncMock(return_value={}))
    anchorings = []
    real_enrich = nodes_mod.enrich_provenance

    def counted(fields: dict, anchored: list[dict]) -> None:
        anchorings.append(dict(fields["contract_no"]))
        real_enrich(fields, anchored)

    monkeypatch.setattr(nodes_mod, "enrich_provenance", counted)
    files = [
        {
            "filename": scan_name,
            "identified_type": "合同",
            "text": "",
            "is_scanned": True,
            "page_count": 3,
            "pages": [],
            "file_id": file_store.put(_material_pdf()),
        },
        {
            "filename": approval,
            "identified_type": "审批表",
            "text": f"合同编号：{_CONTRACT_NO}",
            "is_scanned": False,
            "pages": [{"page": 1, "text": f"合同编号：{_CONTRACT_NO}"}],
        },
    ]
    fields = {"contract_no": {"value": _CONTRACT_NO, "src": f"《{scan_name}》第2页"}}
    report = "虚构校验报告---HIGHLIGHT---虚构高亮列表"
    monkeypatch.setattr(nodes_mod, "chat", AsyncMock(side_effect=[fields, report]))
    run_id = asyncio.run(runner.run_analyze(files, True, owner="lawyer01")).run_id
    body = _case(monkeypatch, run_id=run_id)
    assert len(anchorings) == 2
    node = body["extracted_fields"]["contract_no"]
    assert node["src"] == f"《{approval}》" and not _uncertain_src(node["src"]) and node["channel"] == "text"
    assert node["source_file"] is None and set(node["source_candidates"]) == {scan_name, approval}
    loc = body["material_locations"]["contract_no"]
    assert [(c["name"], c["chosen"], c.get("cited_at_extraction"), c.get("page")) for c in loc["candidates"]] == [
        (scan_name, True, True, 2),
        (approval, False, None, None),
    ]
