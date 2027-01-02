# 审核工作区：Word 材料显示解析文本并高亮命中片段（#247）。
#   Word 不转 PDF、不暂存：材料面板取系统解析出的文字显示，按锚定命中片段（anchor）标出位置。
#   只有逐字命中（anchor_literal 为 True）才标；同一片段出现多处时标锚定取的那一处（第一处守数字边界的），
#   另报其余处数；等价命中（金额、日期写法不同）不标，只显示文字并说明原因。
#   取 Word 文字的接口与材料下载接口同一安全口径：只有发起分析的账号能取，别人的、过期的会话一律 404，
#   响应禁止缓存，文件名不进 URL。
# 材料、账号均为虚构。
import asyncio
import json
from pathlib import Path
from unittest.mock import AsyncMock

import fitz
from fastapi.testclient import TestClient

from app import config
from app.agent import nodes as nodes_mod
from app.agent import runner
from app.services import auth_store, file_store, run_log
from app.services.anchoring import anchor_value
from app.services.word_material import word_mark

_WORD = "虚构梧桐项目安装合同.docx"
_SCAN = "虚构审批表.pdf"
_CONTRACT_NO = "WTAZ20260815"
_ADDRESS = "虚构市梧桐区凤栖路88号"
# 解析出的 Word 文字：段落之间换行；地址出现两次（首部与签署栏），合同编号出现一次；
# 合同总价写成「900,000.00」，金额 900000 按等价命中（写法不同）
_WORD_TEXT = "\n".join(
    [
        "虚构梧桐项目电梯安装合同",
        f"合同编号：{_CONTRACT_NO}",
        f"安装地址：{_ADDRESS}",
        "合同总价：人民币900,000.00元",
        f"签署地点：{_ADDRESS}",
    ]
)


def _scan_pdf() -> bytes:
    doc = fitz.open()
    page = doc.new_page(width=200, height=200)
    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 40, 40), False)
    pix.set_rect(pix.irect, (60, 120, 200))
    page.insert_image(page.rect, pixmap=pix)
    return doc.tobytes()


def _files() -> list[dict]:
    return [
        # Word：解析成一页、没有暂存编号（与 file_parser._parse_docx 的输出相同）
        {
            "filename": _WORD,
            "identified_type": "未知",
            "text": _WORD_TEXT,
            "is_scanned": False,
            "page_count": 1,
            "pages": [{"page": 1, "text": _WORD_TEXT}],
            "file_id": None,
        },
        # 扫描件：「未知」类型，agent 不对它按需 OCR，测试不发外部请求
        {
            "filename": _SCAN,
            "identified_type": "未知",
            "text": "虚构审批表",
            "is_scanned": True,
            "page_count": 1,
            "pages": [{"page": 1, "text": "虚构审批表"}],
            "file_id": file_store.put(_scan_pdf()),
        },
    ]


_FIELDS = {
    "contract_no": {"value": _CONTRACT_NO, "src": f"《{_WORD}》"},
    "install_address": {"value": _ADDRESS, "src": f"《{_WORD}》"},
    "total_amount": {"value": 900000, "src": f"《{_WORD}》"},
}


def _client(monkeypatch, user: str) -> TestClient:
    monkeypatch.setattr(config, "AUTH_ENABLED", True)
    auth_store.create_user(user, "虚构的足够长密码123")
    from app.main import app

    client = TestClient(app)
    client.cookies.update({"session": auth_store.create_session(user)})
    return client


def _start_case(monkeypatch, **fields: dict) -> str:
    monkeypatch.setattr(nodes_mod, "chat", AsyncMock(side_effect=[{**_FIELDS, **fields}]))
    return asyncio.run(runner.run_analyze(_files(), True, owner="lawyer01")).run_id


def _case(monkeypatch, **fields: dict) -> tuple[TestClient, str, dict]:
    run_id = _start_case(monkeypatch, **fields)
    client = _client(monkeypatch, "lawyer01")
    res = client.get(f"/api/case/{run_id}")
    assert res.status_code == 200
    return client, run_id, res.json()


def _text_url(run_id: str, loc: dict) -> str:
    return f"/api/case/{run_id}/material/{loc['material']}/text"


# ── 标出位置（纯函数）────────────────────────────────────────────────────────
def test_single_literal_hit_marked_at_its_position():
    text = "甲方：虚构公司\n合同编号：WTAZ20260815\n乙方：虚构电梯公司"
    mark = word_mark(text, "WTAZ20260815", True)
    start = text.index("WTAZ20260815")
    assert mark == {
        "mark": {"start": start, "end": start + len("WTAZ20260815")},
        "others": 0,
        "unmarked": None,
    }


def test_repeated_text_marks_first_and_counts_the_others():
    # 锚定取第一处：高亮锚定选中的那一处，另报「文中另有 N 处相同文字」
    text = "地址：虚构路1号\n收货地址：虚构路1号\n签署地点：虚构路1号"
    mark = word_mark(text, "虚构路1号", True)
    assert mark["mark"] == {"start": 3, "end": 3 + len("虚构路1号")}
    assert mark["others"] == 2


def test_repeated_text_marks_the_one_anchoring_picks():
    # 锚定先按空白写法也相同的精确子串找：值「甲 乙」在「甲乙……甲 乙」里取后一处，标的也是后一处
    text = "甲乙公司\n甲 乙公司"
    mark = word_mark(text, "甲 乙", True)
    assert mark["mark"] == {"start": text.index("甲 乙"), "end": text.index("甲 乙") + 3}
    assert mark["others"] == 1


def test_split_number_inside_longer_number_follows_anchoring_boundary():
    # 值被换行拆开时锚定按去空白后的文字判数字边界（_fuzzy_hit）：前面账号里的「900\n00AZ」去空白后紧连「6222」，
    # 锚定不取它；标出的应是后面的合同编号，也不把账号里的片段算作「另有一处」（PR #315 Codex 评审）
    text = "其他编号：6222 900\n00AZ\n合同编号：900\n00AZ"
    mark = word_mark(text, "90000AZ", True)
    second = text.rindex("900")
    assert mark["mark"] == {"start": second, "end": second + len("900\n00AZ")}
    assert mark["others"] == 0


def test_overlapping_repeats_count_once():
    # 「ABAB」在「ABABAB」里重叠命中两次，只是同一串字：算一处
    assert word_mark("ABABAB", "ABAB", True)["others"] == 0


def test_hit_across_paragraph_break_covers_the_break():
    # 锚定去空白后比对：值在原文里被换行断开时照样标出，范围包含中间的换行
    text = "安装地址：虚构市梧桐区\n凤栖路88号"
    mark = word_mark(text, "虚构市梧桐区凤栖路88号", True)["mark"]
    assert text[mark["start"] : mark["end"]] == "虚构市梧桐区\n凤栖路88号"


def test_number_inside_longer_number_not_marked():
    # 与锚定同一数字边界：账号里的「90000」不算，标在金额那一处，也不算作另一处
    text = "账号：6222090000123\n金额：90000元"
    mark = word_mark(text, "90000", True)
    assert mark["mark"]["start"] == text.index("90000元")
    assert mark["others"] == 0


def test_spaced_decimal_marked_the_way_anchoring_decides():
    # 小数点旁夹空白、换行的金额（#302）：锚定不认里面的「90000」，这里也不标、不算另一处；读对的「90000.50」整段标出
    for spaced in ("90000. 50", "90000 .50", "90000.\n50", "90000\n.50"):
        text = f"暂估价：{spaced}元\n合同总价：90000元"
        assert anchor_value("90000", text).literal is True
        mark = word_mark(text, "90000", True)
        assert mark["mark"]["start"] == text.rindex("90000")
        assert mark["others"] == 0
        only = f"暂估价：{spaced}元"
        assert anchor_value("90000", only).hit is False
        assert word_mark(only, "90000", True)["mark"] is None
        assert anchor_value("90000.50", only).literal is True
        whole = word_mark(only, "90000.50", True)["mark"]
        assert only[whole["start"] : whole["end"]] == spaced


def test_amount_after_list_number_is_marked_whole():
    # 序号后面自带千分位的金额：锚定认整个金额、不认里面的「500」，这里标的也一样
    text = "已付款：\n1. 234,500.00元"
    assert anchor_value("234,500.00", text).literal is True
    assert word_mark(text, "234,500.00", True)["mark"]["start"] == text.index("234")
    assert anchor_value("500", text).hit is False
    assert word_mark(text, "500", True)["mark"] is None


def test_decimal_amount_before_another_amount_is_marked_whole():
    # 表格一行的几格各占一行：「45,000.50」后面是另一个金额，标整个金额，不标里面的「45,000」
    text = "未付款金额\n45,000.50\n5,000.00\n"
    assert anchor_value("45,000", text).hit is False
    assert word_mark(text, "45,000", True)["mark"] is None
    assert anchor_value("45,000.50", text).literal is True
    assert word_mark(text, "45,000.50", True)["mark"]["start"] == text.index("45,000.50")


def test_clause_after_list_number_is_marked():
    # 列表序号后面以数字开头的条款原文：锚定照常命中，这里照常标出（#302）
    clause = "30个工作日内支付至合同总价的60%"
    text = f"付款方式：\n2. {clause}"
    assert anchor_value(clause, text).literal is True
    assert word_mark(text, clause, True)["mark"]["start"] == text.index(clause)


def test_fullwidth_text_marked_on_original_characters():
    # NFKC 归一后比对：原文是全角字母数字，标出的是原文里那几个全角字
    text = "合同编号：ＷＴＡＺ２０２６"
    mark = word_mark(text, "WTAZ2026", True)["mark"]
    assert text[mark["start"] : mark["end"]] == "ＷＴＡＺ２０２６"


def test_offsets_count_utf16_units_for_rare_characters():
    # 前端按 UTF-16 下标切字符串：扩展区汉字（如「𠀀」）占两个单位，下标要与前端一致
    text = "𠀀虚构公司"
    mark = word_mark(text, "虚构公司", True)["mark"]
    assert mark == {"start": 2, "end": 6}


def test_equivalent_hit_not_marked():
    # 等价命中（金额写法不同）：只显示文字、说明原因，不按字面去找，免得标到别处
    assert word_mark("合同总价：玖拾万元整", "900000", False) == {
        "mark": None,
        "others": 0,
        "unmarked": "equivalent",
    }


def test_literal_hit_not_found_in_text_not_marked():
    # 字面命中却在文字里找不到（锚定比的文字与显示的不同）：不标，说明未能标出位置
    assert word_mark("虚构公司", "别的公司", True)["unmarked"] == "not_located"
    # 升级前的字段没有 anchor_literal：不标
    assert word_mark("虚构公司", "虚构公司", None)["unmarked"] == "not_located"


# ── 案件结果里的材料定位 ─────────────────────────────────────────────────────
def test_word_field_located_with_mark_on_parsed_text(monkeypatch):
    client, run_id, body = _case(monkeypatch)
    loc = body["material_locations"]["contract_no"]
    assert loc["reason"] == "normal" and loc["page"] == 1 and loc["boxes"] == []
    start = _WORD_TEXT.index(_CONTRACT_NO)
    assert loc["word"] == {
        "mark": {"start": start, "end": start + len(_CONTRACT_NO)},
        "others": 0,
        "unmarked": None,
    }
    res = client.get(_text_url(run_id, loc))
    assert res.status_code == 200
    assert "no-store" in res.headers["cache-control"]
    text = res.json()["text"]
    assert text == _WORD_TEXT
    assert text[loc["word"]["mark"]["start"] : loc["word"]["mark"]["end"]] == _CONTRACT_NO


def test_word_field_repeated_reports_other_occurrences(monkeypatch):
    _, _, body = _case(monkeypatch)
    word = body["material_locations"]["install_address"]["word"]
    assert word["mark"]["start"] == _WORD_TEXT.index(_ADDRESS)
    assert word["others"] == 1


def test_word_equivalent_amount_not_marked(monkeypatch):
    # 原文写「900,000.00」、值是 900000：按等价命中，不标位置，面板说明写法不同
    _, _, body = _case(monkeypatch)
    assert body["extracted_fields"]["total_amount"]["anchor_literal"] is False
    loc = body["material_locations"]["total_amount"]
    assert loc["reason"] == "normal"
    assert loc["word"] == {"mark": None, "others": 0, "unmarked": "equivalent"}


def test_pdf_location_has_no_word_part(monkeypatch):
    # PDF 的定位不带 word：响应与以前一致
    _, _, body = _case(
        monkeypatch, contract_title={"value": "虚构审批表", "src": f"《{_SCAN}》第1页"}
    )
    assert "word" not in body["material_locations"]["contract_title"]


def test_word_unverified_field_shows_text_without_mark(monkeypatch):
    # 原文未找到：以前 Word 打不开（cannot_open），现在显示 Word 文字，不标位置，由面板提示核对
    _, _, body = _case(
        monkeypatch,
        contract_title={"value": "虚构的并不存在的标题", "src": f"《{_WORD}》第1页"},
    )
    assert "原文未找到" in body["extracted_fields"]["contract_title"]["src"]
    loc = body["material_locations"]["contract_title"]
    assert loc["reason"] == "not_found" and loc["page"] == 1 and loc["boxes"] == []
    assert loc["word"] == {"mark": None, "others": 0, "unmarked": None}


def test_missing_field_lists_word_as_viewable(monkeypatch):
    client, run_id, body = _case(monkeypatch, contract_sign_date={"value": None, "src": ""})
    materials = body["material_locations"]["contract_sign_date"]["materials"]
    word = next(m for m in materials if m["name"] == _WORD)
    assert word["read"] == [1] and word["word"] is True and word["material"]
    scan = next(m for m in materials if m["name"] == _SCAN)
    assert "word" not in scan
    assert client.get(_text_url(run_id, word)).json()["text"] == _WORD_TEXT


# ── 取 Word 文字接口的安全口径 ───────────────────────────────────────────────
def test_word_text_of_other_account_gets_404(monkeypatch):
    _, run_id, body = _case(monkeypatch)
    url = _text_url(run_id, body["material_locations"]["contract_no"])
    other = _client(monkeypatch, "lawyer02")
    res = other.get(url)
    assert res.status_code == 404
    assert "no-store" in res.headers["cache-control"]
    missing = other.get(f"/api/case/{run_id}/material/{'0' * 32}/text")
    assert res.json() == missing.json()


def test_word_text_of_expired_case_gets_404(monkeypatch):
    client, run_id, body = _case(monkeypatch)
    url = _text_url(run_id, body["material_locations"]["contract_no"])
    monkeypatch.setattr(config, "CASE_RETENTION_DAYS", -1)
    assert client.get(url).status_code == 404


def test_word_text_not_from_other_session_or_as_pdf(monkeypatch):
    # A 会话 Word 的引用放到 B 会话的 URL 上取不到；Word 的引用取不到 PDF，扫描件的引用取不到 Word 文字
    client, first, body = _case(
        monkeypatch, contract_title={"value": "虚构审批表", "src": f"《{_SCAN}》第1页"}
    )
    second = _start_case(monkeypatch)
    ref = body["material_locations"]["contract_no"]["material"]
    scan_ref = body["material_locations"]["contract_title"]["material"]
    assert client.get(f"/api/case/{first}/material/{ref}/text").status_code == 200
    assert client.get(f"/api/case/{second}/material/{ref}/text").status_code == 404
    assert client.get(f"/api/case/{first}/material/{ref}").status_code == 404
    assert client.get(f"/api/case/{first}/material/{scan_ref}").status_code == 200
    assert client.get(f"/api/case/{first}/material/{scan_ref}/text").status_code == 404


def test_word_filename_and_text_never_in_url_or_run_log(monkeypatch):
    client, run_id, body = _case(monkeypatch)
    url = _text_url(run_id, body["material_locations"]["contract_no"])
    assert "虚构" not in url and ".docx" not in url
    assert client.get(url).status_code == 200
    headers = json.dumps(dict(client.get(url).headers), ensure_ascii=False)
    assert "虚构" not in headers
    raw = Path(run_log.RUN_LOG_PATH).read_text(encoding="utf-8")
    assert _WORD not in raw and _CONTRACT_NO not in raw and _ADDRESS not in raw


def test_conflict_source_from_word_carries_word_text():
    # 冲突字段（#255）的来源是 Word：小标签切换后显示 Word 解析文字，标出位置的口径与单一定位相同
    from app.services.material_location import locate_fields

    fields = {
        "install_address": {
            "value": _ADDRESS,
            "src": f"《{_WORD}》",
            "verified": True,
            "source_file": _WORD,
            "page": 1,
            "anchor": _ADDRESS,
            "anchor_literal": True,
        }
    }
    validations = [{"key": "x", "is_conflict": True, "related_fields": ["install_address"]}]
    loc = locate_fields("r" * 32, fields, _files()[:1], validations)["install_address"]
    assert loc["reason"] == "conflict"
    (source,) = loc["sources"]
    assert source["field"] == "install_address" and source["name"] == _WORD
    assert source["page"] == 1 and source["reason"] == "normal"
    assert source["word"]["mark"]["start"] == _WORD_TEXT.index(_ADDRESS)
    assert source["word"]["others"] == 1


# Word 标注的运行日志（PR #315 维护者决定第 3 点）：与 PDF 画框的 material_highlight 同一口径，只记字段 key、
# 类别（marked 逐字命中 / equivalent 写法不同 / not_located 未能标出）、计数和材料类型 word，不记取值、文件名
_WORD_EVENT_KEYS = {"ts", "run_id", "event", "field", "page", "result", "hits", "material", "user"}


def _word_events() -> dict[str, dict]:
    raw = Path(run_log.RUN_LOG_PATH).read_text(encoding="utf-8")
    events = [json.loads(line) for line in raw.splitlines() if '"material_highlight"' in line]
    return {e["field"]: e for e in events if e.get("material") == "word"}


def test_word_marking_logged_with_key_category_and_count_only(monkeypatch):
    _case(
        monkeypatch,
        contract_title={"value": "虚构的并不存在的标题", "src": f"《{_WORD}》第1页"},
    )
    events = _word_events()
    for event in events.values():
        assert set(event) <= _WORD_EVENT_KEYS, event
        assert event["page"] == 1
    # 逐字命中：hits 为文中相同文字的处数（标出锚定那一处，其余处由面板提示）
    assert (events["contract_no"]["result"], events["contract_no"]["hits"]) == ("marked", 1)
    assert (events["install_address"]["result"], events["install_address"]["hits"]) == ("marked", 2)
    assert (events["total_amount"]["result"], events["total_amount"]["hits"]) == ("equivalent", 0)
    # 原文未找到不标、不记（同 PDF：原文未找到不搜坐标、不记画框日志）
    assert "contract_title" not in events
    raw = Path(run_log.RUN_LOG_PATH).read_text(encoding="utf-8")
    for secret in (_WORD, _CONTRACT_NO, _ADDRESS, "900,000.00", "虚构的并不存在的标题"):
        assert secret not in raw


def test_word_conflict_source_logged_once():
    # 冲突来源是 Word 时同样记；来源字段同时也有单一定位时只记一条（同 PDF）
    import asyncio as aio

    from app.services.material_highlight import add_boxes

    word = {"mark": None, "others": 0, "unmarked": "not_located"}
    loc = {"material": "c" * 32, "page": 1, "reason": "normal", "word": word}
    locations = {
        "install_address": {
            "reason": "conflict",
            "sources": [{"field": "contract_no", "name": _WORD, **loc}],
        },
        "contract_no": dict(loc),
    }
    out = aio.run(add_boxes("r" * 32, locations, {}, _files()[:1]))
    assert out["contract_no"]["boxes"] == []
    assert out["install_address"]["sources"][0]["boxes"] == []
    raw = Path(run_log.RUN_LOG_PATH).read_text(encoding="utf-8")
    lines = [json.loads(x) for x in raw.splitlines() if '"material_highlight"' in x]
    assert [(e["field"], e["material"], e["result"], e["hits"]) for e in lines] == [
        ("contract_no", "word", "not_located", 0)
    ]
