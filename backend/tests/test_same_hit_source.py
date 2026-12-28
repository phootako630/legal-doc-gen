# 多份材料同等命中时「系统所选」与派生字段的材料定位（#354）：
#   - 模型出处写的文件不在同等命中的候选里、或出处没写文件时，锚定改写 / 补上的那份只是按上传顺序挑的，
#     不标「系统所选」；模型写的文件补读后才命中的，出处不改回（PR #434 维护者决定，选 A），只在候选里把它排第一、
#     标「抽取时所写」（extraction.SRC_FILE_CITED_BY_MODEL、material_location._same_hit_candidates）；
#   - 派生字段（被告名称等）沿用的上游字段同等命中时，材料面板按上游列出全部候选，不跳到出处前缀写的那一份
#     （derived_fields.CITE_FIELD、material_location.locate_noted_fields）。
# 整条链（抽取 → 锚定 → 派生 → 定位）见 test_material_field_notes.py。材料、名称均为虚构。
import pytest
from pydantic import ValidationError

from app.agent.state import SameHitLocation
from app.services.complaint_renderer import _uncertain_src
from app.services.derived_fields import CITE_FIELD, apply_derived_fields
from app.services.extraction import (
    SRC_FILE_CITED_BY_MODEL,
    SRC_SPOT_CITED_BY_MODEL,
    enrich_provenance,
)
from app.services.material_location import locate_noted_fields

_NAME = "虚构梧桐电梯工程有限公司"
_NO = "WTAZ20260815"
_SALE = "虚构买卖合同.pdf"
_INSTALL = "虚构安装合同.pdf"
_NOTICE = "虚构工程联系单.pdf"
_RUN = "r" * 32


def _scan(name: str, kind: str, texts: list[str]) -> dict:
    # 暂存了的扫描件：材料面板能查看，派生字段能跳页、候选带材料引用与页码（定位不读暂存的文件本身）
    pages = [{"page": i, "text": t} for i, t in enumerate(texts, start=1)]
    return {
        "filename": name,
        "identified_type": kind,
        "is_scanned": True,
        "file_id": f"id-{name}",
        "page_count": len(pages),
        "pages": pages,
    }


def _files() -> list[dict]:
    """上传顺序：买卖合同（第 1 页写着甲方名称与合同编号）、安装合同（第 2 页写着）、工程联系单（都不含）。"""
    return [
        _scan(_SALE, "合同", [f"买方：{_NAME}\n合同编号：{_NO}"]),
        _scan(_INSTALL, "合同", ["封面", f"甲方：{_NAME}\n合同编号：{_NO}"]),
        _scan(_NOTICE, "未知", ["工程联系单 无名称"]),
    ]


def _party_a(src: str) -> dict:
    fields = {"contract_party_a": {"value": _NAME, "src": src}}
    enrich_provenance(fields, _files())
    return fields["contract_party_a"]


def test_cited_file_outside_candidates_is_marked_as_picked_by_system():
    # 模型写的是联系单（没有这个名称）：锚定把出处改成按上传顺序的第一份（买卖合同），记下模型原本写的是联系单
    node = _party_a(f"《{_NOTICE}》第1页")
    assert node["src"].startswith(f"《{_SALE}》")
    assert node["source_file"] is None and node["source_candidates"] == [_SALE, _INSTALL]
    assert node[SRC_FILE_CITED_BY_MODEL] == _NOTICE


def test_src_without_file_is_marked_as_picked_by_system():
    # 出处只写「合同盖章页」：锚定补上的文件同样是按上传顺序挑的，记下模型没写文件
    node = _party_a("合同盖章页")
    assert node["src"].startswith(f"《{_SALE}》")
    assert SRC_FILE_CITED_BY_MODEL in node and node[SRC_FILE_CITED_BY_MODEL] is None


def _contract_no(src: str) -> dict:
    # 合同当事人只在出处写的那份合同里找（extraction._resolve_party），写对了合同就不会同等命中；
    # 「模型写的文件在候选里」用合同编号测
    fields = {"contract_no": {"value": _NO, "src": src}}
    enrich_provenance(fields, _files())
    return fields


def test_cited_file_among_candidates_is_not_marked():
    # 模型写的就是安装合同：锚定按它打破平局，出处里的文件是模型写的，不加标记
    node = _contract_no(f"《{_INSTALL}》第2页")["contract_no"]
    assert node["src"].startswith(f"《{_INSTALL}》第2页")
    assert set(node["source_candidates"]) == {_SALE, _INSTALL} and node["source_file"] is None
    assert SRC_FILE_CITED_BY_MODEL not in node


def test_mark_survives_second_anchoring():
    # OCR 补读后再锚定一次：这时 src 已是第一次改写的买卖合同，看上去像模型写的。记下的联系单仍须留着，合同当事人也不能
    # 因此只在买卖合同里找（extraction._resolve_party），仍同等命中两份合同
    fields = {"contract_party_a": {"value": _NAME, "src": f"《{_NOTICE}》第1页"}}
    enrich_provenance(fields, _files())
    enrich_provenance(fields, _files())
    node = fields["contract_party_a"]
    assert node[SRC_FILE_CITED_BY_MODEL] == _NOTICE
    assert node["source_file"] is None and node["source_candidates"] == [_SALE, _INSTALL]
    assert node["src"].startswith(f"《{_SALE}》")


def test_mark_dropped_when_value_is_cleared():
    fields = {"contract_party_a": {"value": _NAME, "src": f"《{_NOTICE}》第1页"}}
    enrich_provenance(fields, _files())
    fields["contract_party_a"]["value"] = None
    enrich_provenance(fields, _files())
    assert not {SRC_FILE_CITED_BY_MODEL, SRC_SPOT_CITED_BY_MODEL} & fields["contract_party_a"].keys()


def _locations(src: str, validations: list[dict] | None = None, located: set[str] | None = None) -> tuple[dict, dict]:
    fields = {"contract_party_a": {"value": _NAME, "src": src}}
    enrich_provenance(fields, _files())
    apply_derived_fields(fields)
    return fields, locate_noted_fields(_RUN, fields, _files(), validations or [], located or set())


def test_same_hit_picked_by_upload_order_marks_none_as_chosen():
    _, out = _locations(f"《{_NOTICE}》第1页")
    loc = out["contract_party_a"]
    assert loc["reason"] == "same_hit" and "source" not in loc
    assert [(c["name"], c["chosen"]) for c in loc["candidates"]] == [(_SALE, False), (_INSTALL, False)]


def test_same_hit_cited_by_model_keeps_chosen_first():
    fields = _contract_no(f"《{_INSTALL}》第2页")
    out = locate_noted_fields(_RUN, fields, _files(), [], set())
    # 出处现在写的就是模型写的那份：照旧「系统所选」，不带抽取时所写的标记
    assert [(c["name"], c["chosen"], c.get("cited_at_extraction")) for c in out["contract_no"]["candidates"]] == [
        (_INSTALL, True, None),
        (_SALE, False, None),
    ]


def test_derived_field_lists_upstream_candidates_instead_of_jumping():
    # 被告名称沿用合同甲方的出处（「《买卖合同》；按律师规则……」、页码 1），但甲方同等命中两份：
    # 材料面板列出甲方的全部候选并带 source，不按出处前缀跳到买卖合同第 1 页
    fields, out = _locations(f"《{_NOTICE}》第1页")
    node = fields["defendant_name"]
    assert node["src"].startswith(f"《{_SALE}》") and node["page"] == 1
    assert node[CITE_FIELD] == "contract_party_a"
    assert out["defendant_name"] == {**out["contract_party_a"], "source": "rule"}


def test_same_hit_candidates_carry_material_and_page():
    _, out = _locations(f"《{_NOTICE}》第1页")
    assert [(c["page"], bool(c["material"])) for c in out["contract_party_a"]["candidates"]] == [
        (1, True),
        (2, True),
    ]


def test_derived_field_does_not_jump_when_upstream_conflict_is_checked():
    # 上游字段同等命中、但校验判为冲突（材料面板按冲突来源显示）：派生字段不列同等命中候选，也不按出处前缀跳到
    # 买卖合同第 1 页，只按来源提示
    conflict = [{"is_conflict": True, "related_fields": ["contract_party_a"]}]
    _, out = _locations(f"《{_NOTICE}》第1页", conflict)
    assert "contract_party_a" not in out
    assert out["defendant_name"] == {"reason": "derived", "source": "rule"}


def test_derived_field_does_not_jump_when_upstream_src_says_conflict():
    # 出处文字写了「不一致」：上游按冲突显示，派生字段同样不跳到某一份
    fields = {"contract_party_a": {"value": _NAME, "src": f"《{_NOTICE}》第1页"}}
    enrich_provenance(fields, _files())
    fields["contract_party_a"]["src"] += "；与审批表不一致"
    apply_derived_fields(fields)
    out = locate_noted_fields(_RUN, fields, _files(), [], set())
    assert "contract_party_a" not in out
    assert out["defendant_name"] == {"reason": "derived", "source": "rule"}


def test_derived_field_does_not_jump_when_upstream_already_located():
    # 断点候选已给上游定位（located）：派生字段同样不跳到某一份
    _, out = _locations(f"《{_NOTICE}》第1页", located={"contract_party_a"})
    assert out["defendant_name"] == {"reason": "derived", "source": "rule"}


def test_derived_field_still_jumps_when_upstream_hit_one_material():
    # 只有安装合同写着甲方名称：上游不是同等命中，派生字段照旧跳到出处页（#256 的跳页口径）
    fields = {"contract_party_a": {"value": _NAME, "src": f"《{_INSTALL}》第2页"}}
    files = [f for f in _files() if f["filename"] != _SALE]
    enrich_provenance(fields, files)
    apply_derived_fields(fields)
    out = locate_noted_fields(_RUN, fields, files, [], set())
    assert fields["contract_party_a"]["source_file"] == _INSTALL
    loc = out["defendant_name"]
    assert (loc["reason"], loc["source"], loc["page"]) == ("derived", "rule", 2) and loc["material"]


def test_derived_field_without_cited_upstream_records_no_cite_field():
    # 上游出处没写文件名（律师在断点改过的值）：派生值不加前缀，也不记上游字段
    fields = {"contract_party_a": {"value": _NAME, "src": "律师确认修改"}}
    apply_derived_fields(fields)
    assert CITE_FIELD not in fields["defendant_name"]


def _seal_files() -> list[dict]:
    """两份合同都在封面写着甲方名称，盖章的页在后面：甲第 3 页、乙第 2 页（上传顺序：甲、乙）。"""
    return [
        _scan(_SALE, "合同", [f"买方：{_NAME}", "价格表", f"买方（盖章）：{_NAME}"]),
        _scan(_INSTALL, "合同", [f"甲方：{_NAME}", f"甲方（盖章）：{_NAME}"]),
    ]


def test_candidates_keep_the_seal_spot_of_a_src_without_file():
    # 出处只写「合同签章页」、两份合同同等命中（#398 评审）：每份候选都照 #353 跳到它的盖章页，
    # 不是只有锚定挑的那一份跳盖章页、另一份跳封面
    fields = {"contract_party_a": {"value": _NAME, "src": "合同签章页"}}
    enrich_provenance(fields, _seal_files())
    assert fields["contract_party_a"]["page"] == 3
    out = locate_noted_fields(_RUN, fields, _seal_files(), [], set())
    assert [(c["name"], c["page"]) for c in out["contract_party_a"]["candidates"]] == [(_SALE, 3), (_INSTALL, 2)]


def test_candidates_without_seal_spot_still_take_the_first_hit():
    # 出处写的不是签章类位置（「合同首页」）：候选照旧取各自第一处命中
    fields = {"contract_party_a": {"value": _NAME, "src": "合同首页"}}
    enrich_provenance(fields, _seal_files())
    out = locate_noted_fields(_RUN, fields, _seal_files(), [], set())
    assert [(c["name"], c["page"]) for c in out["contract_party_a"]["candidates"]] == [(_SALE, 1), (_INSTALL, 1)]


def _before_after_ocr() -> tuple[list[dict], list[dict]]:
    """
    第一次锚定时买卖合同（先上传）还没 OCR、没有文字，只有安装合同命中；按需 OCR 补读后两份都写着甲方名称与合同编号。
    """
    after = _files()[:2]
    before = [{**after[0], "pages": []}, after[1]]
    return before, after


def _text(name: str, kind: str, texts: list[str]) -> dict:
    # 文字版 PDF，不暂存：材料面板打不开，候选只列名字
    pages = [{"page": i, "text": t} for i, t in enumerate(texts, start=1)]
    return {"filename": name, "identified_type": kind, "is_scanned": False, "pages": pages, "text": "\n".join(texts)}


def _cand(c: dict) -> tuple:
    """候选的（名字，chosen，cited_at_extraction，页码）；没给的键为 None。"""
    return c["name"], c["chosen"], c.get("cited_at_extraction"), c.get("page")


def _mixed_before_after(scan_texts: list[str]) -> tuple[list[dict], list[dict]]:
    """扫描的买卖合同（先上传）第一次锚定时还没 OCR；文字版安装合同第 1 页写着甲方名称与合同编号。"""
    scan = _scan(_SALE, "合同", scan_texts)
    text = _text(_INSTALL, "合同", [f"甲方：{_NAME}\n合同编号：{_NO}"])
    return [{**scan, "pages": []}, text], [scan, text]


def test_model_cited_file_hit_after_ocr_is_chosen_without_changing_src():
    # 模型写的是扫描的买卖合同第 2 页（#397 评审 Spec 1，构造）：第一次锚定只有文字版安装合同命中，出处改写成安装合同；
    # 补读后买卖合同也命中。维护者决定（PR #434 评审，选 A）：出处与状态不因补读而变（仍是文字版、不标待核实），
    # 只在候选里把模型写的买卖合同标「系统所选」排第一，页码按模型写的位置（第 2 页）重新锚定
    before, after = _mixed_before_after([f"合同编号：{_NO}", f"合同编号：{_NO}"])
    fields = {"contract_no": {"value": _NO, "src": f"《{_SALE}》第2页"}}
    enrich_provenance(fields, before)
    first = dict(fields["contract_no"])
    assert first["src"].startswith(f"《{_INSTALL}》") and not _uncertain_src(first["src"])
    enrich_provenance(fields, after)
    node = fields["contract_no"]
    assert (node["src"], node["page"], node["channel"]) == (first["src"], 1, "text")
    assert not _uncertain_src(node["src"])
    assert node["source_file"] is None and set(node["source_candidates"]) == {_SALE, _INSTALL}
    out = locate_noted_fields(_RUN, fields, after, [], set())
    # 标 chosen 的买卖合同不是出处现在写的那份：另带 cited_at_extraction，材料面板标「抽取时所写」而不是「系统所选」
    assert [_cand(c) for c in out["contract_no"]["candidates"]] == [
        (_SALE, True, True, 2),
        (_INSTALL, False, None, None),
    ]


def test_party_cited_contract_hit_after_ocr_is_chosen_at_its_seal_page():
    # 合同当事人同样按 A（PR #434 维护者决定）：模型写「《买卖合同》签章页」，买卖合同是扫描件，封面与第 3 页盖章处都有
    # 名称；第一次锚定只有文字版安装合同命中，出处改写成它。补读后两份同等命中：出处与状态保持第一次锚定的结论（文字版
    # 安装合同、不标待核实），不改到扫描的买卖合同；候选里买卖合同标「系统所选」排第一，页码照 #353 取盖章页（第 3 页），
    # 被告名称列出的候选同样如此
    before, after = _mixed_before_after([f"买方：{_NAME}", "价格表", f"买方（盖章）：{_NAME}"])
    fields = {"contract_party_a": {"value": _NAME, "src": f"《{_SALE}》签章页"}}
    enrich_provenance(fields, before)
    first = dict(fields["contract_party_a"])
    assert first["src"].startswith(f"《{_INSTALL}》") and not _uncertain_src(first["src"])
    enrich_provenance(fields, after)
    node = fields["contract_party_a"]
    assert (node["src"], node["page"], node["channel"]) == (first["src"], 1, "text")
    assert not _uncertain_src(node["src"])
    assert node["source_file"] is None and set(node["source_candidates"]) == {_SALE, _INSTALL}
    apply_derived_fields(fields)
    out = locate_noted_fields(_RUN, fields, after, [], set())
    for key in ("contract_party_a", "defendant_name"):
        assert [_cand(c) for c in out[key]["candidates"]] == [
            (_SALE, True, True, 3),
            (_INSTALL, False, None, None),
        ], key


@pytest.mark.parametrize("ocr_later", [False, True])
def test_party_cited_correctly_is_unchanged_across_two_anchorings(ocr_later):
    # 正常情况（出处本身写对了合同）：两次锚定都只在出处写的安装合同里核对，不加记号；买卖合同先读到还是补读后才读到都一样
    before, after = _before_after_ocr()
    fields = {"contract_party_a": {"value": _NAME, "src": f"《{_INSTALL}》第2页"}}
    for files in ([before, after] if ocr_later else [after, after]):
        enrich_provenance(fields, files)
        node = fields["contract_party_a"]
        assert node["source_file"] == _INSTALL and node["source_candidates"] == [_INSTALL]
        assert node["src"].startswith(f"《{_INSTALL}》第2页") and node["page"] == 2
        assert not {"src_file_by_system", SRC_FILE_CITED_BY_MODEL, SRC_SPOT_CITED_BY_MODEL} & node.keys()


def test_node_from_before_upgrade_keeps_old_behaviour():
    # 升级前 checkpoint 里的节点只有布尔记号 src_file_by_system、没记模型写的是哪份：照旧不认出处里的文件是模型写的，
    # 再锚定仍同等命中两份合同、都不标「系统所选」，也不补记新键
    fields = {"contract_party_a": {"value": _NAME, "src": f"《{_SALE}》（OCR识别，请核实）", "src_file_by_system": True}}
    enrich_provenance(fields, _files())
    node = fields["contract_party_a"]
    assert node["src_file_by_system"] is True and SRC_FILE_CITED_BY_MODEL not in node
    assert node["source_file"] is None and node["source_candidates"] == [_SALE, _INSTALL]
    out = locate_noted_fields(_RUN, fields, _files(), [], set())
    assert [c["chosen"] for c in out["contract_party_a"]["candidates"]] == [False, False]


_BREACH = "甲方逾期付款的，每日按欠款的万分之五支付违约金。"


@pytest.mark.parametrize("ocr_later", [False, True])
def test_derived_field_keeps_model_choice_of_upstream(ocr_later):
    # 两份合同用同一个模板、违约条款逐字同等命中，模型写的是买卖合同（在候选里）：逾期利息计算标准沿用违约条款的出处，
    # 材料面板列出的候选第一份是买卖合同、标「系统所选」（#397 评审 Spec 2）。ocr_later：买卖合同补读后才命中（Spec 1）
    files = [
        _scan(_SALE, "合同", ["买卖合同", _BREACH]),
        _scan(_INSTALL, "合同", ["安装合同", "价格表", _BREACH]),
    ]
    fields = {
        "breach_clause_text": {"value": _BREACH, "src": f"《{_SALE}》第2页第八条"},
        "breach_interest_rate_text": {"value": None, "src": ""},
    }
    for anchored in ([{**files[0], "pages": []}, files[1]], files) if ocr_later else (files,):
        enrich_provenance(fields, anchored)
    apply_derived_fields(fields)
    assert fields["interest_rate_basis"][CITE_FIELD] == "breach_clause_text"
    out = locate_noted_fields(_RUN, fields, files, [], set())
    assert out["interest_rate_basis"]["source"] == "rule"
    # 补读后才命中时出处仍是安装合同，买卖合同带抽取时所写的标记
    assert [_cand(c) for c in out["interest_rate_basis"]["candidates"]] == [
        (_SALE, True, True if ocr_later else None, 2),
        (_INSTALL, False, None, 3),
    ]


def test_only_rule_derived_fields_list_upstream_candidates():
    # 同等命中带 source 的只有按规则推出的派生字段（#397 评审 Standards 1）：原告信息表、律师固定号码类不沿用上游出处。
    # 构造一个带着 cite_field 的原告信息表字段：不列上游候选，只按来源提示，响应模型也只认 source 为 rule
    fields, _ = _locations(f"《{_NOTICE}》第1页")
    fields["plaintiff_credit_code"] = {**fields["defendant_name"], "value": "91000000MA00000000"}
    out = locate_noted_fields(_RUN, fields, _files(), [], set())
    assert out["plaintiff_credit_code"] == {"reason": "derived", "source": "plaintiff_table"}
    assert SameHitLocation.model_validate(out["defendant_name"]).source == "rule"
    with pytest.raises(ValidationError):
        SameHitLocation.model_validate({**out["defendant_name"], "source": "plaintiff_table"})


def test_other_candidates_also_take_the_seal_page_the_model_wrote():
    # 其余候选也按模型原本写的签章类位置取页（PR #434 第 2 轮评审 Spec 建议 2）：模型写「《买卖合同》签章页」，买卖合同
    # 补读前没有文字；安装合同也是扫描件，第 1、3 页都有甲方名称。补读后两份同等命中，安装合同这份候选取第 3 页（盖章页），
    # 不取封面。字段自己的页码第二次锚定时退回第一处命中（出处改写时丢了「签章页」，#440），所以同一份材料，字段页码与
    # 候选页码可能不同
    sale = _scan(_SALE, "合同", [f"买方：{_NAME}", "价格表", f"买方（盖章）：{_NAME}"])
    install = _scan(_INSTALL, "合同", [f"甲方：{_NAME}", "安装范围", f"甲方（盖章）：{_NAME}"])
    fields = {"contract_party_a": {"value": _NAME, "src": f"《{_SALE}》签章页"}}
    enrich_provenance(fields, [{**sale, "pages": []}, install])
    assert fields["contract_party_a"]["src"].startswith(f"《{_INSTALL}》")
    enrich_provenance(fields, [sale, install])
    out = locate_noted_fields(_RUN, fields, [sale, install], [], set())
    assert [_cand(c) for c in out["contract_party_a"]["candidates"]] == [
        (_SALE, True, True, 3),
        (_INSTALL, False, None, 3),
    ]
