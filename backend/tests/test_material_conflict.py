# 审核工作区 S5（#255）：冲突字段按来源分标签。
#   - 冲突断点的候选值带结构化来源 source_fields（值取自哪些抽取字段），推算值为空列表；
#   - 案件结果里冲突字段的材料定位按来源列出（材料、页码，文字页上字面命中的带框，口径同单一定位）；
#   - 升级前的会话（checkpoint 里的候选没有 source_fields）照常取回、照常续审，候选的 source_fields 为 None。
# 校验与比对仍由确定性代码完成；断点仍由律师选值，系统不替律师选。
# 材料、账号均为虚构；上传材料用 PyMuPDF 现场生成（带文字层的页模拟文字页），按扫描件暂存，类型记「未知」，
# agent 不对它们按需 OCR，测试不发外部请求。
import asyncio
import json
from unittest.mock import AsyncMock

import fitz
from fastapi.testclient import TestClient

from app import config
from app.agent import nodes as nodes_mod
from app.agent import runner
from app.services import auth_store, file_store, run_log
from app.services.material_location import material_ref

_APPROVAL = "虚构梧桐项目审批表.pdf"
_CONTRACT = "虚构梧桐项目安装合同.pdf"
_CONTRACT_NO = "WTAZ20260815"

_QTY_FIELDS = {
    "elevator_qty_by_approval": {"value": "6台", "src": f"《{_APPROVAL}》第1页"},
    "elevator_qty_by_contract": {"value": "5台", "src": f"《{_CONTRACT}》第2页"},
}


def _pdf(lines_by_page: list[list[str]]) -> bytes:
    """每页按行写字（文字页）。"""
    doc = fitz.open()
    for lines in lines_by_page:
        page = doc.new_page(width=300, height=300)
        for i, line in enumerate(lines):
            page.insert_text((20, 40 + i * 20), line, fontname="china-s", fontsize=10)
    return doc.tobytes()


def _staged(name: str, lines_by_page: list[list[str]]) -> dict:
    pdf = _pdf(lines_by_page)
    with fitz.open(stream=pdf, filetype="pdf") as doc:
        pages = [{"page": i + 1, "text": p.get_text()} for i, p in enumerate(doc)]
    return {
        "filename": name,
        "identified_type": "未知",
        "text": "\n".join(p["text"] for p in pages),
        "is_scanned": True,
        "page_count": len(pages),
        "pages": pages,
        "file_id": file_store.put(pdf),
    }


def _approval(staged: bool = True) -> dict:
    lines = [["虚构梧桐项目审批表", "审批台数：6台"]]
    if staged:
        return _staged(_APPROVAL, lines)
    # 文字版审批表：没有暂存，材料面板打不开
    return {
        "filename": _APPROVAL,
        "identified_type": "未知",
        "text": "\n".join(lines[0]),
        "is_scanned": False,
        "page_count": 1,
        "pages": [{"page": 1, "text": "\n".join(lines[0])}],
        "file_id": None,
    }


def _contract() -> dict:
    return _staged(
        _CONTRACT,
        [["虚构梧桐项目电梯安装合同"], [f"合同编号：{_CONTRACT_NO}", "签约台数：5台"]],
    )


def _client(monkeypatch, workspace: bool = True) -> TestClient:
    monkeypatch.setattr(config, "AUTH_ENABLED", True)
    monkeypatch.setattr(config, "REVIEW_WORKSPACE_ENABLED", workspace, raising=False)
    auth_store.create_user("lawyer01", "虚构的足够长密码123")
    from app.main import app

    client = TestClient(app)
    client.cookies.update({"session": auth_store.create_session("lawyer01")})
    return client


def _qty_conflict_case(monkeypatch, approval_staged: bool = True) -> tuple[str, TestClient]:
    """
    审批表 6 台、合同 5 台、没有验收报告：系统先暂停问律师起诉状写几台（台数确认断点）；律师不选，
    校验节点按确定性比对判冲突，再暂停请律师核实冲突（冲突断点，带候选值）。
    """
    # 第一次是抽取；律师在冲突断点作答后，校验节点再调一次写校验报告
    report = "虚构校验报告---HIGHLIGHT---虚构高亮列表"
    monkeypatch.setattr(
        nodes_mod, "chat", AsyncMock(side_effect=[dict(_QTY_FIELDS), report])
    )
    files = [_approval(approval_staged), _contract()]
    run_id = asyncio.run(runner.run_analyze(files, True, owner="lawyer01")).run_id
    client = _client(monkeypatch)
    first = client.get(f"/api/case/{run_id}").json()["pending"]
    assert first["kind"] == "confirm" and first["field_keys"] == ["elevator_qty"]
    res = client.post("/api/resume", json={"run_id": run_id, "decisions": {"elevator_qty": ""}})
    assert res.status_code == 200
    return run_id, client


def test_qty_conflict_candidates_carry_structured_sources(monkeypatch):
    monkeypatch.setattr(run_log, "RUN_LOG_ENABLED", True)
    run_id, client = _qty_conflict_case(monkeypatch)
    logged_before = len(_highlight_events())
    body = client.get(f"/api/case/{run_id}").json()
    pending = body["pending"]
    assert pending["kind"] == "conflict"
    # 候选值仍是确定性代码列出的各来源现值，系统不替律师选；每个候选带结构化来源
    assert [
        (o["value"], o["source_fields"]) for o in pending["field_options"]["elevator_qty"]
    ] == [("6", ["elevator_qty_by_approval"]), ("5", ["elevator_qty_by_contract"])]
    assert "审批表写 6 台" in pending["field_options"]["elevator_qty"][0]["source"]

    # 材料面板：台数按来源分小标签，各自跳到所在材料、所在页
    approval_ref = material_ref(run_id, _file_id(run_id, _APPROVAL))
    contract_ref = material_ref(run_id, _file_id(run_id, _CONTRACT))
    loc = body["material_locations"]["elevator_qty"]
    assert loc["reason"] == "conflict"
    assert [
        (s["field"], s["name"], s["material"], s["page"]) for s in loc["sources"]
    ] == [
        ("elevator_qty_by_approval", _APPROVAL, approval_ref, 1),
        ("elevator_qty_by_contract", _CONTRACT, contract_ref, 2),
    ]
    assert approval_ref != contract_ref
    assert all(s["reason"] in ("normal", "ocr_uncertain") for s in loc["sources"])
    # 来源字段本身也是冲突字段（台数校验涉及它们）：只有自己这一个来源
    own = body["material_locations"]["elevator_qty_by_contract"]
    assert [(s["field"], s["page"]) for s in own["sources"]] == [("elevator_qty_by_contract", 2)]
    # 材料引用能从材料下载接口取到这份材料
    assert client.get(f"/api/case/{run_id}/material/{contract_ref}").status_code == 200
    # 来源字段既是台数的来源、又是自己的冲突定位：一次取案件只搜一次、只记一条画框日志
    fields = [e["field"] for e in _highlight_events()[logged_before:]]
    assert fields.count("elevator_qty_by_contract") == 1
    assert len(fields) == len(set(fields))


def _highlight_events() -> list[dict]:
    return [
        json.loads(line)
        for line in open(run_log.RUN_LOG_PATH, encoding="utf-8").read().splitlines()
        if '"material_highlight"' in line
    ]


def _file_id(run_id: str, name: str) -> str:
    graph_files = asyncio.run(_files(run_id))
    return next(f["file_id"] for f in graph_files if f["filename"] == name)


async def _files(run_id: str) -> list[dict]:
    from app.agent.graph import get_graph

    graph = await get_graph()
    snapshot = await graph.aget_state({"configurable": {"thread_id": run_id}})
    return snapshot.values["files"]


def test_conflict_source_without_viewable_page_gives_only_the_field(monkeypatch):
    # 审批表是没有暂存的文字版材料：这个来源定不到页，只给字段 key，材料面板显示它的出处文字
    run_id, client = _qty_conflict_case(monkeypatch, approval_staged=False)
    loc = client.get(f"/api/case/{run_id}").json()["material_locations"]["elevator_qty"]
    approval, contract = loc["sources"]
    assert approval == {
        "field": "elevator_qty_by_approval",
        "name": None,
        "material": None,
        "page": None,
        "reason": None,
        "boxes": [],
    }
    assert contract["page"] == 2 and contract["material"]


def test_conflict_source_on_text_page_is_boxed_like_a_single_location(monkeypatch):
    # 出处写了「不一致」的字段审核页显示冲突：唯一的来源是字段自身，文字页上字面命中照常画框（规则同 #252），
    # 运行日志照常记一条，只有字段 key、页码、结果与计数
    monkeypatch.setattr(run_log, "RUN_LOG_ENABLED", True)
    fields = {
        "contract_no": {
            "value": _CONTRACT_NO,
            "src": f"《{_CONTRACT}》第2页（与审批表记载不一致）",
        },
    }
    report = "虚构校验报告---HIGHLIGHT---虚构高亮列表"
    monkeypatch.setattr(nodes_mod, "chat", AsyncMock(side_effect=[fields, report]))
    run_id = asyncio.run(runner.run_analyze([_contract()], True, owner="lawyer01")).run_id
    body = _client(monkeypatch).get(f"/api/case/{run_id}").json()
    assert "不一致" in body["extracted_fields"]["contract_no"]["src"]
    loc = body["material_locations"]["contract_no"]
    assert loc["reason"] == "conflict"
    (source,) = loc["sources"]
    assert (source["field"], source["page"], source["name"]) == ("contract_no", 2, _CONTRACT)
    assert len(source["boxes"]) == 1
    events = _highlight_events()
    assert [(e["field"], e["page"], e["result"]) for e in events] == [("contract_no", 2, "boxed")]


def test_old_checkpoint_candidates_without_structured_sources_still_work(monkeypatch):
    # 升级前的会话：断点 checkpoint 里的候选只有 value、source。照常取回（source_fields 为 None，前端退回显示
    # 出处文字），照常续审：续审时校验节点从头重跑，按律师的决定写回字段
    real = nodes_mod.conflict_options

    def old_shape(checks, fields):
        return {
            key: [{"value": o["value"], "source": o["source"]} for o in options]
            for key, options in real(checks, fields).items()
        }

    monkeypatch.setattr(nodes_mod, "conflict_options", old_shape)
    run_id, client = _qty_conflict_case(monkeypatch)
    body = client.get(f"/api/case/{run_id}").json()
    options = body["pending"]["field_options"]["elevator_qty"]
    assert [(o["value"], o["source_fields"]) for o in options] == [("6", None), ("5", None)]

    monkeypatch.setattr(nodes_mod, "conflict_options", real)
    res = client.post(
        "/api/resume", json={"run_id": run_id, "decisions": {"elevator_qty": "5"}}
    )
    assert res.status_code == 200, res.text
    after = res.json()
    assert after["pending"] is None
    assert after["extracted_fields"]["elevator_qty"]["value"] == "5"


def test_switch_off_gives_no_conflict_locations(monkeypatch):
    run_id, client = _qty_conflict_case(monkeypatch)
    monkeypatch.setattr(config, "REVIEW_WORKSPACE_ENABLED", False, raising=False)
    off = client.get(f"/api/case/{run_id}").json()
    assert off["material_locations"] == {}
    # 候选的结构化来源与开关无关：断点数据照常带上
    assert off["pending"]["field_options"]["elevator_qty"][0]["source_fields"]


# ── 台数确认断点（kind=confirm）也带结构化来源（PR #310 维护者决定第 1、2 点）────────────────────────────
_ACCEPTANCE = "虚构梧桐项目验收报告.pdf"


def _acceptance() -> dict:
    return _staged(_ACCEPTANCE, [["虚构梧桐项目验收报告"], ["验收合格台数：4台"]])


def _confirm_case(monkeypatch, fields: dict, files: list[dict]) -> tuple[str, TestClient, dict]:
    """抽取后停在台数确认断点（系统暂停问律师起诉状写几台），返回会话、客户端与取回的案件。"""
    report = "虚构校验报告---HIGHLIGHT---虚构高亮列表"
    monkeypatch.setattr(nodes_mod, "chat", AsyncMock(side_effect=[dict(fields), report]))
    run_id = asyncio.run(runner.run_analyze(files, True, owner="lawyer01")).run_id
    client = _client(monkeypatch)
    body = client.get(f"/api/case/{run_id}").json()
    assert body["pending"]["kind"] == "confirm"
    assert body["pending"]["field_keys"] == ["elevator_qty"]
    return run_id, client, body


def _sources(loc: dict) -> list[tuple[str, int | None]]:
    return [(s["field"], s["page"]) for s in loc["sources"]]


def test_qty_confirm_without_acceptance_candidates_carry_structured_sources(monkeypatch):
    # 没有验收报告：候选台数与原来的 options 一样（顺序、取值都不变），另带结构化来源；
    # 材料面板按来源字段在取案件时现算材料与页码
    run_id, client, body = _confirm_case(monkeypatch, _QTY_FIELDS, [_approval(), _contract()])
    pending = body["pending"]
    assert pending["options"] == ["6", "5"]
    candidates = pending["field_options"]["elevator_qty"]
    assert [(o["value"], o["source_fields"]) for o in candidates] == [
        ("6", ["elevator_qty_by_approval"]),
        ("5", ["elevator_qty_by_contract"]),
    ]
    assert "审批表写 6 台" in candidates[0]["source"]
    loc = body["material_locations"]["elevator_qty"]
    assert loc["reason"] == "conflict"
    assert _sources(loc) == [("elevator_qty_by_approval", 1), ("elevator_qty_by_contract", 2)]
    assert all(s["material"] for s in loc["sources"])
    # resume 请求格式不变：律师选一个台数即写回，系统不替律师选
    res = client.post("/api/resume", json={"run_id": run_id, "decisions": {"elevator_qty": "5"}})
    assert res.status_code == 200, res.text
    assert res.json()["extracted_fields"]["elevator_qty"]["value"] == "5"


def test_qty_three_sources_all_differ(monkeypatch):
    # 台数三源互不一致（审批表 6、合同 5、验收报告 4）：合同与验收报告不一致，系统暂停请律师确认写几台。
    # 候选仍是合同与验收报告两个台数（与 options 一致）；材料面板列出三个来源，各自跳到所在材料、所在页
    fields = {
        **_QTY_FIELDS,
        "elevator_qty_by_acceptance": {"value": "4台", "src": f"《{_ACCEPTANCE}》第2页"},
    }
    _, _, body = _confirm_case(monkeypatch, fields, [_approval(), _contract(), _acceptance()])
    pending = body["pending"]
    assert pending["options"] == ["4", "5"]
    assert [(o["value"], o["source_fields"]) for o in pending["field_options"]["elevator_qty"]] == [
        ("4", ["elevator_qty_by_acceptance"]),
        ("5", ["elevator_qty_by_contract"]),
    ]
    loc = body["material_locations"]["elevator_qty"]
    assert _sources(loc) == [
        ("elevator_qty_by_approval", 1),
        ("elevator_qty_by_contract", 2),
        ("elevator_qty_by_acceptance", 2),
    ]
    assert [s["name"] for s in loc["sources"]] == [_APPROVAL, _CONTRACT, _ACCEPTANCE]


def test_old_confirm_checkpoint_without_candidates_still_works(monkeypatch):
    # 升级前的台数确认断点：checkpoint 里只有 options、没有 field_options。照常取回（field_options 为空，
    # 前端照旧显示 options 按钮），照常续审
    monkeypatch.setattr(nodes_mod, "qty_confirm_options", lambda fields, keys: [])
    run_id, client, body = _confirm_case(monkeypatch, _QTY_FIELDS, [_approval(), _contract()])
    assert body["pending"]["field_options"] == {}
    assert body["pending"]["options"] == ["6", "5"]
    res = client.post("/api/resume", json={"run_id": run_id, "decisions": {"elevator_qty": "6"}})
    assert res.status_code == 200, res.text
    assert res.json()["extracted_fields"]["elevator_qty"]["value"] == "6"
