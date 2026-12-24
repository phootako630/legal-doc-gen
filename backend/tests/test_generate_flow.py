# generate 流程测试：/api/generate 确定性渲染（无 LLM），标注按字段状态贴；全文、分段、docx 一起返回且内容一致
import asyncio
import base64
import io
import re

import docx
import pytest
from docx.enum.text import WD_COLOR_INDEX
from fastapi.testclient import TestClient

from app.main import app
from app.routers.generate import GenerateRequest, generate
from tests.test_complaint_docx import _arbitration_fields, _fields


def _run(fields):
    return asyncio.run(generate(GenerateRequest(validated_json=fields)))


def test_generate_is_deterministic_no_llm():
    fields = {
        "plaintiff_name_final": {"value": "某电梯公司", "src": "《审批表》"},
        "total_amount": {"value": 894934, "src": "《审批表》"},
        "paid_amount": {"value": 638667.2, "src": "《审批表》"},
        "unpaid_amount": {"value": 256266.8, "src": "《审批表》"},
        "contract_sign_date": {"value": "2023-05-01", "src": "《审批表》"},
    }
    # 两次渲染完全一致（确定性，无 LLM 随机性）
    a = _run(fields).complaint_text
    b = _run(fields).complaint_text
    assert a == b
    assert a.startswith("民 事 起 诉 状")
    # 填空值包在 ⟦…⟧ 里，前端预览与后端排 Word 都据此标黄
    assert "支付剩余合同款¥⟦256266.8⟧元" in a
    assert "⟦2023年5月1日⟧" in a


def test_generate_marks_missing_and_conflict():
    fields = {
        "total_amount": {"value": 900000, "src": "《审批表》"},  # 与已付+未付不勾稽
        "paid_amount": {"value": 638667.2, "src": "《审批表》"},
        "unpaid_amount": {"value": 256266.8, "src": "《审批表》"},
        # plaintiff_name_final 缺失
    }
    text = _run(fields).complaint_text
    assert "【待补充】" in text  # 缺失字段
    assert "【高亮冲突：" in text  # 金额冲突


_MISSING = {"value": None, "src": ""}
_OCR = {"value": "南京虚构置业有限公司", "src": "《合同》（扫描件）OCR"}


def _as_in_word(text: str) -> str:
    """去掉只给预览页看的标记，剩下的就是 Word 里的文字。"""
    return re.sub("⚠️ 待核实：|[⟦⟧]", "", re.sub("【高亮冲突：([^】]*)】", r"\1", text))


@pytest.mark.parametrize(
    ("make_fields", "title", "claims"),
    [(_fields, "民 事 起 诉 状", "诉讼请求："), (_arbitration_fields, "仲 裁 申 请 书", "仲裁请求：")],
    ids=["起诉状", "仲裁申请书"],
)
def test_generate_returns_same_content_as_text_paragraphs_and_docx(make_fields, title, claims):
    # 带上缺失、待核实、金额冲突（已付 + 欠款 ≠ 总价）三种标记
    fields = make_fields() | {
        "defendant_legal_rep": _MISSING,
        "defendant_name": _OCR,
        "paid_amount": {"value": 600000, "src": "《审批表》"},
    }
    res = TestClient(app).post("/api/generate", json={"validated_json": fields})
    assert res.status_code == 200
    body = res.json()
    text, paragraphs = body["complaint_text"], body["paragraphs"]
    for mark in ("【待补充】", "⚠️ 待核实：", "【高亮冲突："):
        assert mark in text

    lines = [line.strip() for line in text.split("\n") if line.strip()]
    assert [p["text"] for p in paragraphs if p["kind"] != "blank"] == lines
    assert paragraphs[0] == {"kind": "title", "text": title}
    assert {"kind": "heading", "text": claims} in paragraphs

    document = docx.Document(io.BytesIO(base64.b64decode(body["docx_base64"], validate=True)))
    assert [p.text for p in document.paragraphs] == [_as_in_word(p["text"]) for p in paragraphs]
    assert not re.search("高亮|待核实|[⟦⟧]", "".join(p.text for p in document.paragraphs))
    # 标黄的就是全文里的填空值
    highlighted = "".join(
        r.text for p in document.paragraphs for r in p.runs if r.font.highlight_color == WD_COLOR_INDEX.YELLOW
    )
    assert highlighted == _as_in_word("".join(re.findall("⟦[^⟧]*⟧", text)))
