# 多份材料同等命中时「系统所选」与派生字段的材料定位（#354）：
#   - 模型出处写的文件不在同等命中的候选里、或出处没写文件时，锚定改写 / 补上的那份只是按上传顺序挑的，
#     不标「系统所选」（extraction.SRC_FILE_BY_SYSTEM、material_location._same_hit_candidates）；
#   - 派生字段（被告名称等）沿用的上游字段同等命中时，材料面板按上游列出全部候选，不跳到出处前缀写的那一份
#     （derived_fields.CITE_FIELD、material_location.locate_noted_fields）。
# 整条链（抽取 → 锚定 → 派生 → 定位）见 test_material_field_notes.py。材料、名称均为虚构。
from app.services.derived_fields import CITE_FIELD, apply_derived_fields
from app.services.extraction import SRC_FILE_BY_SYSTEM, enrich_provenance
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
    # 模型写的是联系单（没有这个名称）：锚定把出处改成按上传顺序的第一份（买卖合同），记下这是系统改写的
    node = _party_a(f"《{_NOTICE}》第1页")
    assert node["src"].startswith(f"《{_SALE}》")
    assert node["source_file"] is None and node["source_candidates"] == [_SALE, _INSTALL]
    assert node[SRC_FILE_BY_SYSTEM] is True


def test_src_without_file_is_marked_as_picked_by_system():
    # 出处只写「合同盖章页」：锚定补上的文件同样是按上传顺序挑的
    node = _party_a("合同盖章页")
    assert node["src"].startswith(f"《{_SALE}》")
    assert node[SRC_FILE_BY_SYSTEM] is True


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
    assert SRC_FILE_BY_SYSTEM not in node


def test_mark_survives_second_anchoring():
    # OCR 补读后再锚定一次：这时 src 已是第一次改写的买卖合同，看上去像模型写的。标记仍须留着，合同当事人也不能
    # 因此只在买卖合同里找（extraction._resolve_party），仍同等命中两份合同
    fields = {"contract_party_a": {"value": _NAME, "src": f"《{_NOTICE}》第1页"}}
    enrich_provenance(fields, _files())
    enrich_provenance(fields, _files())
    node = fields["contract_party_a"]
    assert node[SRC_FILE_BY_SYSTEM] is True
    assert node["source_file"] is None and node["source_candidates"] == [_SALE, _INSTALL]
    assert node["src"].startswith(f"《{_SALE}》")


def test_mark_dropped_when_value_is_cleared():
    fields = {"contract_party_a": {"value": _NAME, "src": f"《{_NOTICE}》第1页"}}
    enrich_provenance(fields, _files())
    fields["contract_party_a"]["value"] = None
    enrich_provenance(fields, _files())
    assert SRC_FILE_BY_SYSTEM not in fields["contract_party_a"]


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
    assert [(c["name"], c["chosen"]) for c in out["contract_no"]["candidates"]] == [
        (_INSTALL, True),
        (_SALE, False),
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
