# 定稿（#452）端到端：线上流程（上传 → 分析 → 断点 → 生成）→ 提交、标记未修改、重新上传、撤回，都经 HTTP 接口。
# 与线上案件快照端到端测试（test_snapshot_export）同一做法：模型和 OCR 在 HTTP 客户端这一层替换。
# 留没留下东西按内容在快照目录里找，不看文件怎么摆。全部虚构数据。
import asyncio
import base64
import io
import json
import os
import struct
import time
import zipfile
from pathlib import Path

import docx
import pytest
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls
from fastapi.testclient import TestClient

from app import config
from app.agent import checkpoint
from app.main import app
from app.services import auth_store, case_snapshot, run_log
from tests.test_snapshot_export import _pdf, online  # noqa: F401 — online 是夹具

DEFENDANT = "虚构丁戊置业有限公司"
CONTRACT_NO = "XG-2099-0002"
FILENAME = "虚构丁戊置业起诉状定稿.docx"
MB = 1024 * 1024

pytestmark = pytest.mark.usefixtures("accounts")


@pytest.fixture(autouse=True)
def drafts_on(online, monkeypatch):  # noqa: F811
    monkeypatch.setattr(config, "FINAL_DRAFT_ENABLED", True, raising=False)
    return online


def _client(user: str = "jia") -> TestClient:
    return TestClient(app, cookies={"session": auth_store.create_session(user)})


def _analyzed(c: TestClient) -> dict:
    """上传、分析、答完断点，停在审核页。"""
    pdf = ("审批表.pdf", _pdf("Shenpibiao 1000 600 300"), "application/pdf")
    files = c.post("/api/upload", files=[("files", pdf)]).json()["files"]
    case = c.post("/api/analyze", json={"files": files}).json()
    done = c.post("/api/resume", json={"run_id": case["run_id"], "decisions": {"total_amount": 900.0}})
    assert done.status_code == 200, done.text
    return done.json()


def _generate(c: TestClient, case: dict, **edits: str) -> dict:
    final = dict(case["extracted_fields"])
    for key, value in ({"contract_no": CONTRACT_NO} | edits).items():
        final[key] = {"value": value, "src": "律师填写"}
    res = c.post("/api/generate", json={"validated_json": final, "run_id": case["run_id"]})
    assert res.status_code == 200, res.text
    return res.json()


def _case(c: TestClient, **edits: str) -> tuple[str, bytes]:
    """走完线上流程、生成了起诉状的案件：（案件编号，下载到的 Word）。"""
    case = _analyzed(c)
    return case["run_id"], base64.b64decode(_generate(c, case, **edits)["docx_base64"])


def _revised(system_docx: bytes, extra: str = "律师补写的虚构事实。") -> bytes:
    """律师在下载的 Word 里加了一段。"""
    document = docx.Document(io.BytesIO(system_docx))
    document.add_paragraph(extra)
    return _saved(document)


def _unrelated(text: str = "虚构的另一份文书") -> docx.document.Document:
    document = docx.Document()
    document.add_paragraph(text)
    return document


def _saved(document) -> bytes:
    buf = io.BytesIO()
    document.save(buf)
    return buf.getvalue()


def _url(run_id: str) -> str:
    return f"/api/case/{run_id}/final-draft"


def _submit(c: TestClient, run_id: str, content: bytes, name: str = FILENAME, **form):
    return c.post(_url(run_id), files={"file": (name, content)}, data=form)


def _listed(c: TestClient, run_id: str) -> dict | None:
    [row] = [x for x in c.get("/api/cases").json() if x["run_id"] == run_id]
    return row["final_draft"]


def _status(c: TestClient, run_id: str) -> str:
    state = _listed(c, run_id)
    assert state is not None
    return state["status"]


def _snapshot_files() -> dict[Path, bytes]:
    return {p: p.read_bytes() for p in Path(config.SNAPSHOT_DIR).rglob("*") if p.is_file()}


def _kept(content: bytes) -> bool:
    return content in _snapshot_files().values()


def _keeps_text(case: dict, complaint_text: str) -> bool:
    """快照里有没有这一次生成的全文。"""
    escaped = json.dumps(complaint_text, ensure_ascii=False)[1:-1].encode()
    return any(escaped in data for p, data in _snapshot_files().items() if case["run_id"] in str(p))


# ── 提交、标记未修改、重新上传、撤回 ─────────────────────────────────────────────


@pytest.mark.parametrize("kind", ["民事起诉状", "仲裁申请书"])
def test_submit_replace_and_withdraw(kind):
    c = _client()
    run_id, word = _case(c, document_kind=kind)
    assert docx.Document(io.BytesIO(word)).paragraphs[0].text.replace(" ", "") == kind
    assert _listed(c, run_id) == {"status": "none", "at": None}

    first, second = _revised(word, "第一稿"), _revised(word, "第二稿")
    before = time.time()
    res = _submit(c, run_id, first)
    assert res.status_code == 200, res.text
    assert res.json()["status"] == "uploaded" and before <= res.json()["at"] <= time.time()
    assert _listed(c, run_id) == res.json() and _kept(first)

    assert _submit(c, run_id, second).json()["status"] == "uploaded"
    assert _kept(second) and not _kept(first)  # 只留最新的一份

    untouched = {p for p, data in _snapshot_files().items() if data != second}
    res = c.delete(_url(run_id))
    assert res.json() == {"status": "none", "at": None} == _listed(c, run_id)
    assert not _kept(second) and set(_snapshot_files()) <= untouched
    assert c.delete(_url(run_id)).status_code == 200  # 再点一次也不报错


@pytest.mark.parametrize("kind", ["民事起诉状", "仲裁申请书"])
def test_mark_unmodified_then_correct_it(kind):
    c = _client()
    run_id, word = _case(c, document_kind=kind)
    res = c.post(f"{_url(run_id)}/unmodified")
    assert res.status_code == 200 and res.json()["status"] == "unmodified" == _status(c, run_id)

    edited = _revised(word)
    assert _submit(c, run_id, edited).json()["status"] == "uploaded"  # 后来又改了
    assert c.post(f"{_url(run_id)}/unmodified").json()["status"] == "unmodified"
    assert not _kept(edited)  # 每个案件只留一份
    assert c.delete(_url(run_id)).json()["status"] == "none" == _status(c, run_id)


def test_regenerating_asks_for_a_new_draft_and_keeps_the_original_pairing():
    c = _client()
    case = _analyzed(c)
    old_text = _generate(c, case, defendant_name="虚构旧名置业有限公司")["complaint_text"]
    draft = _saved(_unrelated(f"被告：虚构旧名置业有限公司，合同 {CONTRACT_NO}"))
    submitted = _submit(c, case["run_id"], draft).json()

    new_text = _generate(c, case, defendant_name="虚构新名置业有限公司")["complaint_text"]
    assert old_text != new_text
    assert _listed(c, case["run_id"]) == {"status": "outdated", "at": submitted["at"]}
    assert _kept(draft)
    # 定稿对应的仍是当时那一份全文，最新生成的一份另存
    assert _keeps_text(case, old_text) and _keeps_text(case, new_text)

    again = _submit(c, case["run_id"], _revised(draft, "虚构新名置业有限公司"))
    assert again.json()["status"] == "uploaded" == _status(c, case["run_id"])

    _generate(c, case)
    assert c.post(f"{_url(case['run_id'])}/unmodified").json()["status"] == "unmodified"
    _generate(c, case)
    assert _status(c, case["run_id"]) == "outdated"  # 标记未修改之后重新生成，同样要提醒


# ── 谁能提交 ───────────────────────────────────────────────────────────────────


def _attempts(c: TestClient, run_id: str, content: bytes) -> list:
    return [
        _submit(c, run_id, content),
        _submit(c, run_id, content, confirmed="true"),
        _submit(c, run_id, b"not a word file"),  # 文件有没有问题也不说：先看是不是本人的案件
        c.post(f"{_url(run_id)}/unmodified"),
        c.delete(_url(run_id)),
    ]


def test_only_the_owner_of_a_generated_case_can_submit():
    c = _client()
    run_id, word = _case(c)
    mine = _revised(word)
    _submit(c, run_id, mine)

    missing = [r.json() for r in _attempts(c, "0" * 32, mine)]
    for user in ("yi", "boss"):  # 管理员没有例外
        refused = _attempts(_client(user), run_id, _revised(word, "别人的稿子"))
        assert [r.status_code for r in refused] == [404] * 5
        assert [r.json() for r in refused] == missing  # 与不存在的案件回答一样
    assert _kept(mine) and _status(c, run_id) == "uploaded"

    not_generated = _analyzed(c)["run_id"]
    assert [r.status_code for r in _attempts(c, not_generated, mine)] == [404] * 5
    assert _listed(c, not_generated) is None  # 不能提交的不显示入口


def test_the_owner_is_still_recognised_after_the_case_expires():
    """7 天到期清除后，会话登记没了：归属只看快照（为 #453 的到期补传留好同一个判断）。"""
    c = _client()
    run_id, word = _case(c)
    asyncio.run(checkpoint.purge_expired(retention_days=0))
    assert c.get("/api/cases").json() == []
    assert _submit(_client("yi"), run_id, word).status_code == 404
    assert _submit(c, run_id, word).json()["status"] == "uploaded"


# ── 文件检查 ───────────────────────────────────────────────────────────────────


def _bomb() -> bytes:
    """压缩后很小、解压后约 300 MB。"""
    buf = io.BytesIO(_saved(_unrelated(DEFENDANT)))
    with zipfile.ZipFile(buf, "a", zipfile.ZIP_DEFLATED) as z, z.open("word/media/a.bmp", "w") as f:
        for _ in range(300):
            f.write(bytes(MB))
    return buf.getvalue()


def _with_part(name: str, change) -> bytes:
    """改掉 .docx 里的一个部件。"""
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(_saved(_unrelated(DEFENDANT)))) as src, zipfile.ZipFile(out, "w") as dst:
        for info in src.infolist():
            data = src.read(info)
            dst.writestr(info.filename, change(data) if info.filename == name else data)
    return out.getvalue()


def _bit_flipped() -> bytes:
    data = bytearray(_with_part("", None))
    data[data.index(b"<w:body>") + 20] ^= 0xFF
    return bytes(data)


def _zip_header(version: int | None = None, flags: int | None = None) -> bytes:
    """改掉压缩包目录里各部件的「解压所需版本」或标志位（部件自己的头里有同样的标志位，一并改）。"""
    data = bytearray(_saved(_unrelated(DEFENDANT)))
    for signature, at in ((b"PK\x01\x02", 6), (b"PK\x03\x04", 4)):
        pos = data.find(signature)
        while pos >= 0:
            if version is not None:
                struct.pack_into("<H", data, pos + at, version)
            if flags is not None:
                struct.pack_into("<H", data, pos + at + 2, flags)
            pos = data.find(signature, pos + 4)
    return bytes(data)


_BODY = "word/document.xml"
_XXE = b'<!DOCTYPE d [<!ENTITY x SYSTEM "file:///etc/hostname">]><w:document'
BAD_FILES = {
    "旧版 Word": ("定稿.doc", lambda: b"\xd0\xcf\x11\xe0", "旧版 Word（.doc）"),
    "改了扩展名的旧版 Word": ("定稿.docx", lambda: b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + bytes(600), "旧版 Word"),
    "PDF": ("定稿.pdf", lambda: _pdf("Dinggao"), "只收 Word（.docx）"),
    "改了扩展名的 PDF": ("定稿.docx", lambda: _pdf("Dinggao"), "无法读取"),
    "空文件": ("定稿.docx", lambda: b"", "无法读取"),
    "截断": ("定稿.docx", lambda: _saved(_unrelated())[:-200], "无法读取"),
    "中间损坏": ("定稿.docx", _bit_flipped, "无法读取"),
    "正文不完整": ("定稿.docx", lambda: _with_part(_BODY, lambda b: b[:-30]), "无法读取"),
    "引用外部实体": ("定稿.docx", lambda: _with_part(_BODY, lambda b: b.replace(b"<w:document", _XXE, 1)), "无法读取"),
    "zip 版本过高": ("定稿.docx", lambda: _zip_header(version=99), "无法读取"),
    "强加密标志": ("定稿.docx", lambda: _zip_header(flags=0x40), "无法读取"),
    "XML 声明不存在的编码": (
        "定稿.docx", lambda: _with_part(_BODY, lambda b: b.replace(b"UTF-8", b"x-xugou", 1)), "无法读取",
    ),
    "带宏": (
        "定稿.docx",
        lambda: _with_part(
            "[Content_Types].xml",
            lambda b: b.replace(
                b"application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml",
                b"application/vnd.ms-word.document.macroEnabled.main+xml",
            ),
        ),
        "宏",
    ),
    "超过上限": ("定稿.docx", lambda: _saved(_unrelated()) + bytes(20 * MB), "20 MB"),
    "解压后过大": ("定稿.docx", _bomb, "解压后过大"),
}


@pytest.mark.parametrize("case", BAD_FILES)
def test_unusable_files_are_explained_and_not_kept(case):
    name, make, reason = BAD_FILES[case]
    c = _client()
    run_id, word = _case(c)
    good = _revised(word)
    _submit(c, run_id, good)
    before = _snapshot_files()

    res = _submit(c, run_id, make(), name, confirmed="true")
    assert res.status_code == 400
    assert reason in res.json()["detail"] and name in res.json()["detail"]
    assert _snapshot_files() == before and _status(c, run_id) == "uploaded"  # 之前交的还在


def test_failed_save_keeps_the_previous_draft(monkeypatch):
    c = _client()
    run_id, word = _case(c)
    good = _revised(word)
    _submit(c, run_id, good)
    before = _snapshot_files()
    replace = os.replace

    def full_disk(src, dst):
        if str(dst).endswith(".json"):
            raise OSError(28, "No space left on device")
        replace(src, dst)

    monkeypatch.setattr(os, "replace", full_disk)
    res = _submit(c, run_id, _revised(word, "没存上的稿子"))
    assert res.status_code == 500 and "没有成功，请稍后重试" in res.json()["detail"]
    assert _snapshot_files() == before and _status(c, run_id) == "uploaded"


# ── 传成别的案件 ───────────────────────────────────────────────────────────────


def _asks(c: TestClient, run_id: str, content: bytes) -> bool:
    res = _submit(c, run_id, content)
    if res.status_code == 200:
        return False
    assert res.status_code == 409 and res.json()["reason"] == "needs_confirmation", res.text
    assert "合同编号" in res.json()["detail"] and "被告名称" in res.json()["detail"]
    assert not _kept(content)
    return True


def test_other_case_is_saved_only_after_confirmation():
    c = _client()
    run_id, _ = _case(c)
    other = _saved(_unrelated("被告：虚构庚辛置业有限公司，合同编号 XG-2099-0009"))
    assert _asks(c, run_id, other) and _status(c, run_id) == "none"
    res = _submit(c, run_id, other, confirmed="true")
    assert res.status_code == 200 and _kept(other) and _status(c, run_id) == "uploaded"


@pytest.mark.parametrize(
    "text",
    [
        f"被告：{DEFENDANT}",
        "合同编号：ＸＧ－２０９９ — ０００２",  # 全角、空格、破折号写法不同，仍是同一个编号
        "被告：虚构丁戊\n置业 有限公司",
    ],
)
def test_either_name_or_number_is_enough(text):
    c = _client()
    run_id, _ = _case(c)
    assert not _asks(c, run_id, _saved(_unrelated(text)))


def _written(*paragraphs: str) -> bytes:
    """一份文书：每项一段；其中的 \\n、\\t 写成 Word 的段内换行、制表符，\u2011 写成 Word 的不间断连字符。"""
    document = docx.Document()
    for text in paragraphs:
        paragraph = document.add_paragraph()
        for i, part in enumerate(text.split("\u2011")):
            if i:
                paragraph.add_run()._r.append(OxmlElement("w:noBreakHyphen"))
            paragraph.add_run(part)
    return _saved(document)


@pytest.mark.parametrize(
    ("contract_no", "text"),
    [
        ("XG-2099-1", "合同编号：XG-2099-12"),
        ("XG-2099-1", "合同编号：XG-2099-1-2"),
        ("2099-001", "合同编号：XG-2099-001"),
        ("9000071", "统一社会信用代码：91440000MA9000071X"),
        ("XG-2099-001、12", "合同编号：XG-2099-12，电梯 12 台"),  # 简写拆出的「12」不单独作依据
        ("XG-2099-1-12", "合同编号：XG-2099-11-2"),
        ("无", "双方对金额无异议"),
        ("209900", "工程款为209900。"),  # 纯数字的编号会撞上金额、邮编、电话
        ("209900号", "邮编：209900"),
        ("2099-001", "合同编号：沪电安字第2099-001号"),
        *(
            ("XG-2099-1", f"合同编号：{other}")
            for other in (
                "XG-2099-1/2", "XG-2099-1.2", "XG-2099-1_2", "ZJ/XG-2099-1", "ZJ.XG-2099-1", "ZJ XG-2099-1",
                "沪XG-2099-1", "XG-2099-1 B", "XG-2099-1补", "XG-2099-1（补）", "XG-2099-1-补", "XG-2099-1号补",
                "XG-2099-1-补充二", "XG-2099-1-增补一", "XG-2099-1-变更一", "XG-2099-1-第二标段", "XG-2099-1-二期工程",
            )
        ),
    ],
)
def test_number_of_another_contract_is_not_this_one(contract_no, text):
    c = _client()
    run_id, _ = _case(c, contract_no=contract_no)
    assert _asks(c, run_id, _written("被告：虚构庚辛置业有限公司", text))


@pytest.mark.parametrize("paragraphs", [["合同编号：XG-2099-1\n2、判令"], ["合同编号：XG-2099-1", "2、判令"]])
def test_next_line_is_not_read_as_part_of_the_number(paragraphs):
    c = _client()
    run_id, _ = _case(c, contract_no="XG-2099-12")
    assert _asks(c, run_id, _written(*paragraphs))


@pytest.mark.parametrize(
    ("contract_no", "paragraphs"),
    [
        ("XG-2099-001", ["合同编号XG-2099-001号"]),
        ("XG-2099-001", ["合同编号：ＸＧ－２０９９－００１"]),
        ("XG-2099-001", ["合同编号：XG - 2099 - 001"]),
        ("XG-2099-001", ["合同编号：XG-2099-\n001"]),
        ("XG-2099-001", ["合同编号：XG–2099—001"]),
        ("XG-2099-001", ["合同编号：XG\u20112099\u2011001"]),
        ("XG-2099-001", ["合同编号：XG-20\u200b99-001"]),  # 从别处粘贴带来的零宽空格
        ("XG-2099-001", ["XG-2099-001-虚构小区"]),
        ("XG-2099-001、002", ["合同编号：XG-2099-001"]),
        ("AH9000071", ["（合同编号：AH9000071）2099年1月"]),
        ("AH9000071", ["合同编号：AH9000071", "2、判令被告支付"]),
        ("AH9000071", ["合同编号：AH9000071\n2、判令被告支付"]),
        ("AH9000071", ["合同编号：AH9000071\t2099年1月"]),
        ("AH9000071", ["合同编号：AH-9000071"]),
        ("AH-9000071", ["合同编号：AH9000071"]),
        ("AH9000071", ["合同编号：AH 9000071"]),
        ("AH9000071", ["No.AH9000071"]),
        ("AH9000071", ["No AH9000071"]),
        ("AH9000071", ["AH9000071《虚构电梯安装合同》"]),
        ("AH9000071", ["《虚构电梯安装合同》（AH9000071）"]),
        ("XG-2099-001号", ["合同编号：XG-2099-001"]),
        ("XG-2099-1", ["XG-2099-1-虚构小区"]),
        ("209900", ["合同编号：209900，签订于2099年"]),
        ("209900", ["合同编号为209900"]),
        ("209900号", ["合同号：209900"]),
    ],
)
def test_ways_of_writing_this_contract_number_are_recognised(contract_no, paragraphs):
    """文中没有被告名称，只凭编号认。"""
    c = _client()
    run_id, _ = _case(c, contract_no=contract_no)
    assert not _asks(c, run_id, _written(*paragraphs))


@pytest.mark.parametrize(
    "paragraphs",
    [
        [f"被告：{DEFENDANT}南京分公司"],
        [f"被告：{DEFENDANT}（南京）分公司"],
        [f"被告：{DEFENDANT}第2分公司"],
        [f"被告：{DEFENDANT}", "第二工程分公司"],
        [f"被告：{DEFENDANT}新疆维吾尔自治区乌鲁木齐市分公司"],
        [f"被告：{DEFENDANT}-南京分公司"],
        [f"被告：{DEFENDANT}【南京】分公司"],
        [f"被告：{DEFENDANT}和平分公司"],
        [f"被告：{DEFENDANT}南京项目部"],
        [f"被告：{DEFENDANT}\n南京项目部"],
        [f"被告：{DEFENDANT}", "南京项目部"],
        [f"被告：南京{DEFENDANT}"],
        [f"被告：（南京）{DEFENDANT}"],
        [f"被告：南京\n{DEFENDANT}"],
    ],
)
def test_name_inside_a_longer_name_is_another_party(paragraphs):
    """分公司、项目部，或名称恰好是另一家公司名称的一部分。"""
    c = _client()
    run_id, _ = _case(c)
    assert _asks(c, run_id, _written(*paragraphs))


@pytest.mark.parametrize(
    "paragraphs",
    [
        [f"{DEFENDANT}与原告虚构电梯有限公司江苏分公司签订合同"],
        [f"被告：{DEFENDANT}", "原告：虚构电梯有限公司江苏分公司"],
        [f"被告：{DEFENDANT}", f"被告：{DEFENDANT}南京分公司"],
        [f"被告：{DEFENDANT}", "虚构小区电梯项目部分款项未付"],
    ],
)
def test_defendant_named_next_to_some_other_branch_still_counts(paragraphs):
    c = _client()
    run_id, _ = _case(c)
    assert not _asks(c, run_id, _written(*paragraphs))


@pytest.mark.parametrize(
    "text",
    [
        "被申请人：{}",
        "被告一：{}",
        "被告（买方）：{}",
        "被告：{}，住所地：虚构市虚构路 1 号",
        "被告：{} 统一社会信用代码：91",
        "被告：{}（以下简称“丁戊公司”）",
    ],
)
def test_ways_of_naming_the_defendant_are_recognised(text):
    """文中没有合同编号，只凭名称认。"""
    c = _client()
    run_id, _ = _case(c)
    assert not _asks(c, run_id, _written(text.format(DEFENDANT)))


@pytest.mark.parametrize(("contract_no", "cells"), [(CONTRACT_NO, ("被告", DEFENDANT)), ("209900", ("合同编号", "209900"))])
def test_label_in_the_table_cell_before_is_recognised(contract_no, cells):
    c = _client()
    run_id, _ = _case(c, contract_no=contract_no)
    document = _unrelated()
    row = document.add_table(1, 2).rows[0]
    row.cells[0].text, row.cells[1].text = cells
    assert not _asks(c, run_id, _saved(document))


def test_name_with_its_own_bracketed_ending_is_recognised():
    c = _client()
    run_id, _ = _case(c, defendant_name=f"{DEFENDANT}（一期）")
    assert not _asks(c, run_id, _written(f"被告：{DEFENDANT}（一期）", "住所地：虚构市"))


@pytest.mark.parametrize("name", ["无", "甲"])
def test_one_character_is_not_a_defendant_name(name):
    c = _client()
    run_id, _ = _case(c, defendant_name=name)
    assert _asks(c, run_id, _written("双方对金额无异议，甲方已付款"))


def test_tracked_changes_are_read_as_accepted():
    """修订痕迹按「接受全部修订」读：删掉的不算有，新加的算；批注等原样保存。"""
    c = _client()
    run_id, _ = _case(c)
    revision = f'<w:{{0}} {nsdecls("w")} w:id="1" w:author="虚构律师"><w:r><w:{{1}}>{{2}}</w:{{1}}></w:r></w:{{0}}>'

    def tracked(tag: str, text_tag: str) -> bytes:
        document = _unrelated()
        document.paragraphs[0]._p.append(parse_xml(revision.format(tag, text_tag, f"被告：{DEFENDANT}")))
        return _saved(document)

    assert _asks(c, run_id, tracked("del", "delText"))
    assert _asks(c, run_id, tracked("moveFrom", "t"))
    inserted = tracked("ins", "t")
    assert not _asks(c, run_id, inserted) and _kept(inserted)


def test_text_in_tables_and_text_boxes_counts():
    c = _client()
    run_id, _ = _case(c)
    table = _unrelated()
    table.add_table(1, 1).cell(0, 0).text = f"被告：{DEFENDANT}"
    assert not _asks(c, run_id, _saved(table))
    box = _unrelated()
    content = OxmlElement("w:txbxContent")
    content.append(parse_xml(f'<w:p {nsdecls("w")}><w:r><w:t>被告：{DEFENDANT}</w:t></w:r></w:p>'))
    box.paragraphs[0].add_run()._r.append(content)
    assert not _asks(c, run_id, _saved(box))


# ── 保留期、权限、日志 ─────────────────────────────────────────────────────────


def _age_snapshots(days: float) -> None:
    then = time.time() - days * 86400
    for path in Path(config.SNAPSHOT_DIR).rglob("*"):
        os.utime(path, (then, then))


def test_draft_is_purged_with_the_snapshot_and_does_not_extend_it():
    c = _client()
    run_id, word = _case(c)
    draft = _revised(word)
    _age_snapshots(179)
    _submit(c, run_id, draft)
    c.post(f"{_url(run_id)}/unmodified")
    _submit(c, run_id, draft)
    case_snapshot.purge_old()
    assert _kept(draft)  # 还没到期

    _age_snapshots(181)
    _submit(c, run_id, draft)  # 到期之后、清理之前又交了一次
    case_snapshot.purge_old()
    assert not [p for p in _snapshot_files() if run_id in str(p) and "calls" not in p.parts]
    assert _submit(c, run_id, draft).status_code == 404


def test_only_the_service_account_can_read_the_files():
    c = _client()
    run_id, word = _case(c)
    draft = _revised(word)
    assert _submit(c, run_id, draft).status_code == 200 and _kept(draft)
    for path in [Path(config.SNAPSHOT_DIR), *Path(config.SNAPSHOT_DIR).rglob("*")]:
        assert path.stat().st_mode & 0o777 == (0o700 if path.is_dir() else 0o600), path


def test_log_has_no_name_or_content(caplog):
    c = _client()
    with caplog.at_level("INFO"):
        run_id, word = _case(c)
        draft = _revised(word, "律师补写的虚构事实")
        _submit(c, run_id, draft)
        _submit(c, run_id, _saved(_unrelated("虚构的另一份文书")))
        _submit(c, run_id, b"PK broken")
        c.post(f"{_url(run_id)}/unmodified")
        c.delete(_url(run_id))
        _submit(_client("yi"), run_id, draft)
    raw = Path(run_log.RUN_LOG_PATH).read_text(encoding="utf-8")
    events = [e for e in map(json.loads, raw.splitlines()) if e["event"] == "final_draft"]
    assert [(e["action"], e["result"]) for e in events] == [
        ("upload", "ok"),
        ("upload", "needs_confirmation"),
        ("upload", "refused"),
        ("unmodified", "ok"),
        ("withdraw", "ok"),
    ]
    assert events[0]["size"] == len(draft)
    assert set().union(*events) == {"ts", "event", "run_id", "user", "action", "size", "result"}
    for secret in (DEFENDANT, CONTRACT_NO, "定稿.docx", "律师补写", "另一份文书"):
        assert secret not in raw and secret not in caplog.text


# ── 不交定稿、开关关闭 ─────────────────────────────────────────────────────────


@pytest.mark.parametrize("off", ["FINAL_DRAFT_ENABLED", "SNAPSHOT_ENABLED"])
def test_switched_off(monkeypatch, off):
    c = _client()
    kept_run, word = _case(c)
    kept = _revised(word)
    _submit(c, kept_run, kept)

    monkeypatch.setattr(config, off, False)
    case = _analyzed(c)
    text = _generate(c, case)["complaint_text"]
    assert [r.status_code for r in _attempts(c, case["run_id"], word)] == [404] * 5
    assert [r.status_code for r in _attempts(c, kept_run, word)] == [404] * 5
    assert _listed(c, case["run_id"]) is None and _listed(c, kept_run) is None
    assert not _keeps_text(case, text)
    assert _kept(kept)  # 之前交的照常留到到期
    _age_snapshots(181)
    case_snapshot.purge_old()
    assert not _kept(kept)


def test_text_of_an_earlier_generation_is_not_left_behind_when_switched_off(monkeypatch):
    """关掉之后重新生成：快照里不能留着上一次的全文，冒充这一次的。"""
    c = _client()
    case = _analyzed(c)
    text = _generate(c, case)["complaint_text"]
    assert _keeps_text(case, text)
    monkeypatch.setattr(config, "FINAL_DRAFT_ENABLED", False)
    _generate(c, case)
    assert not _keeps_text(case, text)


def test_flow_without_a_draft_is_the_same_as_before(monkeypatch):
    """开着但不交：生成结果、案件列表、继续修改、重新生成都与关着时一样。"""

    def walk() -> list:
        c = _client()
        case = _analyzed(c)
        first = _generate(c, case)
        edits = {"version": case["version"], "edits": {"contract_no": "XG-2099-0003"}}
        saved = c.put(f"/api/case/{case['run_id']}/edits", json=edits)
        again = _generate(c, case, contract_no="XG-2099-0003")
        [row] = [x for x in c.get("/api/cases").json() if x["run_id"] == case["run_id"]]
        for changing in ("run_id", "created_at", "expires_at", "final_draft"):
            row.pop(changing)
        docs = [_paragraphs(g.pop("docx_base64")) for g in (first, again)]
        return [first, again, docs, saved.json(), row]

    on = walk()
    monkeypatch.setattr(config, "FINAL_DRAFT_ENABLED", False)
    assert walk() == on


def _paragraphs(docx_base64: str) -> list[str]:
    return [p.text for p in docx.Document(io.BytesIO(base64.b64decode(docx_base64))).paragraphs]


def test_unreadable_draft_record_does_not_break_the_list():
    c = _client()
    run_id, word = _case(c)
    _submit(c, run_id, _revised(word))
    for path in Path(config.SNAPSHOT_DIR).rglob("*.json"):
        if run_id in str(path):
            path.write_text("{坏了", encoding="utf-8")
    assert _listed(c, run_id) is None
