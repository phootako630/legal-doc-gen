# 抽取后的律师规则把关 + 质保金断点（律师确认单第 5、8、9 题）
import asyncio
import copy
from typing import get_args
from unittest.mock import AsyncMock

import pytest

from app.agent import nodes as nodes_mod
from app.agent.runner import run_analyze, run_resume
from app.services import file_store
from app.services.derived_fields import _defendant_seat_court
from app.services.extraction import (
    _CASE_DOC_TYPES,
    CODE_COUNT_MARK,
    apply_registry_source_guard,
    apply_rule_guards,
    enrich_provenance,
    is_registry_file,
    registry_current_hit,
)
from app.services.file_parser import DocType

# ---- 被告住址 / 法定代表人只用工商登记信息（确认单第 5 题；参考地址见确认单（九）第 2 题选 C）----
# 守卫在回原文锚定之后按实际命中的文件判断，不信模型自报的出处。材料与名称都是虚构的。
_ADDR = "虚构市甲区虚构路1号"
_CONTRACT_TEXT = f"电梯安装合同\n甲方：虚构建设有限公司\n注册地址：{_ADDR}\n法定代表人：虚构甲"


def _file(name: str, doc_type: str, text: str) -> dict:
    return {"filename": name, "identified_type": doc_type, "is_scanned": False, "text": text,
            "pages": [{"page": 1, "text": text}]}


_CONTRACT = _file("电梯安装合同.pdf", "合同", _CONTRACT_TEXT)
_QCC_OTHER = _file("被告企查查信息.pdf", "未知", "住所 虚构市乙区另一路9号\n法定代表人 虚构乙")
_QCC_SAME = _file("被告企查查信息.pdf", "未知", f"住所 {_ADDR}\n法定代表人 虚构甲")
_APPROVAL = _file("AH9000001虚构建设有限公司诉讼审批表.pdf", "审批表", "买方单位地址\n虚构市丙区审批路3号")


def _anchor_and_guard(fields: dict, files: list[dict]) -> dict:
    """与抽取节点同序：先回原文锚定，再按锚定结果把关。"""
    enrich_provenance(fields, files)
    apply_registry_source_guard(fields, files)
    return fields


def test_case_doc_types_match_file_parser():
    # 已知案卷类型与上传页的文件类型取值一致：新增类型时守卫要跟着认
    assert _CASE_DOC_TYPES == set(get_args(DocType)) - {"未知"}


def test_cited_registry_but_value_only_in_contract_dropped():
    # 模型出处写企查查，值实际只在合同里命中：按命中的文件判，清空，合同地址挪到参考地址
    fields = {
        "defendant_address": {"value": _ADDR, "src": "《被告企查查信息.pdf》第1页住所"},
        "defendant_legal_rep": {"value": "虚构甲", "src": "《被告企查查信息.pdf》第1页法定代表人"},
    }
    _anchor_and_guard(fields, [_CONTRACT, _QCC_OTHER])
    assert fields["defendant_address"]["value"] is None
    assert "工商登记" in fields["defendant_address"]["src"]
    assert fields["defendant_legal_rep"]["value"] is None
    assert fields["defendant_address_ref"]["value"] == _ADDR
    assert "电梯安装合同.pdf" in fields["defendant_address_ref"]["src"]


def test_no_filename_with_registry_words_in_src_dropped():
    # 出处没写文件名、只带「工商注册地址」字样：不看出处文字，值命中的是合同 → 清空
    fields = {"defendant_address": {"value": _ADDR, "src": "合同首部甲方工商注册地址"}}
    _anchor_and_guard(fields, [_CONTRACT, _QCC_OTHER])
    assert fields["defendant_address"]["value"] is None
    assert fields["defendant_address_ref"]["value"] == _ADDR


def test_approval_form_address_dropped_to_reference():
    fields = {
        "defendant_address": {"value": "虚构市丙区审批路3号", "src": "《AH9000001虚构建设有限公司诉讼审批表.pdf》买方单位地址"},
    }
    _anchor_and_guard(fields, [_APPROVAL, _CONTRACT])
    assert fields["defendant_address"]["value"] is None
    assert fields["defendant_address_ref"]["value"] == "虚构市丙区审批路3号"


@pytest.mark.parametrize(
    ("name", "doc_type"),
    [
        ("虚构工商贸有限公司电梯安装合同.pdf", "合同"),  # 被告名称里的「工商贸」
        ("AH9000001虚构工商贸有限公司诉讼流程.pdf", "审批表"),
        ("合同及营业执照.pdf", "合同"),  # 营业执照与合同合并成一份：按整份认作合同
        ("电梯监督检验报告（虚构市市场监督管理局）.pdf", "验收报告"),  # 已知案卷类型，关键词不算
    ],
)
def test_case_documents_with_registry_like_names_dropped(name, doc_type):
    fields = {"defendant_address": {"value": _ADDR, "src": f"《{name}》甲方地址"}}
    _anchor_and_guard(fields, [_file(name, doc_type, _CONTRACT_TEXT)])
    assert fields["defendant_address"]["value"] is None
    assert fields["defendant_address_ref"]["value"] == _ADDR


@pytest.mark.parametrize(
    "name", ["虚构工商贸有限公司资料.pdf", "虚构工商业广场项目说明.pdf", "工商银行付款回单.pdf", "被告信息.png"]
)
def test_registry_keywords_are_narrow(name):
    # 单独的「工商」不算：工商贸、工商业广场、工商银行；没有关键词的文件名也不算
    assert not is_registry_file(_file(name, "未知", ""))


@pytest.mark.parametrize(
    "name",
    [
        "被告企查查信息.pdf",
        "虚构建设有限公司（爱企查）.png",
        "启信宝截图.jpg",
        "天眼查截图.pdf",
        "国家企业信用信息公示系统查询结果.pdf",
        "被告营业执照.pdf",
        "被告工商登记信息.docx",
        "工商查询结果.pdf",
        "虚构市市场监督管理局登记信息.pdf",
    ],
)
def test_value_hit_in_registry_material_kept(name):
    registry = _file(name, "未知", f"住所 {_ADDR}\n法定代表人 虚构甲")
    fields = {
        "defendant_address": {"value": _ADDR, "src": f"《{name}》第1页住所"},
        "defendant_legal_rep": {"value": "虚构甲", "src": f"《{name}》第1页法定代表人"},
    }
    _anchor_and_guard(fields, [registry, _APPROVAL])
    assert fields["defendant_address"]["value"] == _ADDR
    assert fields["defendant_legal_rep"]["value"] == "虚构甲"
    assert "defendant_address_ref" not in fields


def test_number_in_registry_page_does_not_keep_contract_address():
    # 企查查页面里满是「12」（日期、注册资本）：门牌号不按金额算命中，按字面看合同地址不在企查查里 → 清空
    addr = "虚构市甲区虚构路12号"
    contract = _file("电梯安装合同.pdf", "合同", f"甲方：虚构建设有限公司\n注册地址：{addr}")
    qcc = _file("被告企查查信息.pdf", "未知", "注册资本 1200万元\n成立日期 2012-03-12\n住所 虚构市乙区另一路9号")
    fields = {"defendant_address": {"value": addr, "src": "《被告企查查信息.pdf》第1页住所"}}
    _anchor_and_guard(fields, [contract, qcc])
    assert fields["defendant_address"]["value"] is None
    assert fields["defendant_address_ref"]["value"] == addr


def test_registry_text_with_line_break_inside_value_kept():
    # 工商截图识别出的地址中间断行、合同里是整行：工商材料按字面（去空白）有这个值就保留
    qcc = _file("被告企查查信息.pdf", "未知", "住所 虚构市甲区\n虚构路1号")
    fields = {"defendant_address": {"value": _ADDR, "src": "《被告企查查信息.pdf》第1页住所"}}
    _anchor_and_guard(fields, [_CONTRACT, qcc])
    assert fields["defendant_address"]["value"] == _ADDR


def test_value_tied_between_contract_and_registry_kept():
    # 合同与企查查写着同一地址：命中并列（source_file 为 None），候选里有工商登记材料 → 保留
    fields = {"defendant_address": {"value": _ADDR, "src": "《被告企查查信息.pdf》第1页住所"}}
    _anchor_and_guard(fields, [_CONTRACT, _QCC_SAME])
    assert fields["defendant_address"]["source_file"] is None
    assert fields["defendant_address"]["value"] == _ADDR


# 工商材料里只有当前登记项算数：变更记录、主要人员、股东栏里的旧住址 / 旧法定代表人不算（被告搬过家、换过法代）
_OLD_ADDR, _NEW_ADDR = "虚构市甲区旧路1号", "虚构市乙区新路9号"
_OLD_CONTRACT = _file("电梯安装合同.pdf", "合同",
                      f"甲方：虚构建设有限公司\n注册地址：{_OLD_ADDR}\n法定代表人：虚构甲")


def _registry(text: str) -> dict:
    return _file("被告企查查信息.pdf", "未知", text)


def _old_values_from(src_file: str) -> dict:
    return {
        "defendant_address": {"value": _OLD_ADDR, "src": f"《{src_file}》第1页住所"},
        "defendant_legal_rep": {"value": "虚构甲", "src": f"《{src_file}》第1页法定代表人"},
    }


def test_old_values_in_inline_change_record_dropped():
    # 评审原例：行内「变更前 / 变更后」，旧法代还在主要人员里；值取自合同 → 两项都清空
    qcc = _registry(
        f"法定代表人 虚构乙\n住所 {_NEW_ADDR}\n主要人员 董事 虚构甲\n"
        f"变更记录 住所变更 变更前：{_OLD_ADDR} 变更后：{_NEW_ADDR}\n法定代表人变更 变更前：虚构甲 变更后：虚构乙"
    )
    fields = _anchor_and_guard(_old_values_from("电梯安装合同.pdf"), [_OLD_CONTRACT, qcc])
    assert fields["defendant_address"]["value"] is None
    assert fields["defendant_legal_rep"]["value"] is None
    assert fields["defendant_address_ref"]["value"] == _OLD_ADDR


def test_old_values_in_table_change_record_and_shareholders_dropped():
    # 表格版式：表头「变更前 变更后」，行内「住所变更 旧址 新址」；旧法代在主要人员（监事）与股东栏
    qcc = _registry(
        f"工商信息\n法定代表人 虚构乙\n住所 {_NEW_ADDR}\n主要人员\n序号 姓名 职务\n1 虚构乙 执行董事\n2 虚构甲 监事\n"
        "股东信息\n1 虚构甲 60%\n变更记录\n序号 变更日期 变更项目 变更前 变更后\n"
        f"1 2021-03-01 住所变更 {_OLD_ADDR} {_NEW_ADDR}\n2 2021-03-01 法定代表人变更 虚构甲 虚构乙"
    )
    fields = _anchor_and_guard(_old_values_from("电梯安装合同.pdf"), [_OLD_CONTRACT, qcc])
    assert fields["defendant_address"]["value"] is None
    assert fields["defendant_legal_rep"]["value"] is None


def test_approval_address_found_only_in_change_record_dropped():
    # 值取自审批表，审批表上的旧址在企查查变更记录里：仍清空、挪到参考地址，不推被告住所地法院
    approval = _file("AH9000001虚构建设有限公司诉讼审批表.pdf", "审批表", f"买方单位地址\n{_OLD_ADDR}")
    qcc = _registry(f"法定代表人 虚构乙\n住所 {_NEW_ADDR}\n变更记录 住所变更 变更前：{_OLD_ADDR} 变更后：{_NEW_ADDR}")
    fields = {"defendant_address": {"value": _OLD_ADDR, "src": "《AH9000001虚构建设有限公司诉讼审批表.pdf》买方单位地址"}}
    _anchor_and_guard(fields, [approval, qcc])
    assert fields["defendant_address"]["value"] is None
    assert fields["defendant_address_ref"]["value"] == _OLD_ADDR
    assert "审批表" in fields["defendant_address_ref"]["src"]
    court, _ = _defendant_seat_court(fields, "约定被告所在地法院")
    assert court is None


def test_old_values_taken_from_registry_history_dropped():
    # 模型直接取了企查查变更记录 / 主要人员里的旧值（值只在工商材料里）→ 也清空
    qcc = _registry(
        f"法定代表人 虚构乙\n住所 {_NEW_ADDR}\n主要人员 监事 虚构甲\n"
        f"历史信息 曾用住所 {_OLD_ADDR}\n法定代表人变更 变更前：虚构甲 变更后：虚构乙"
    )
    fields = _anchor_and_guard(_old_values_from("被告企查查信息.pdf"), [qcc])
    assert fields["defendant_address"]["value"] is None
    assert fields["defendant_legal_rep"]["value"] is None


def test_old_values_in_column_change_table_rows_dropped():
    # 按栏列出的变更信息表：「变更事项」栏只写「住所」「法定代表人」，表头的「变更」挨不着第 2、3 行 →
    # 变更信息栏整段排除。第 1 行「主要人员变更」里的「主要人员」后面跟着「变更」，不当栏目标题
    qcc = _registry(
        f"基本信息\n法定代表人：虚构乙\n住所：{_NEW_ADDR}\n变更信息\n序号 变更事项 变更前内容 变更后内容 变更日期\n"
        "1 主要人员变更 虚构丙 虚构丁 2021年03月01日\n"
        f"2 住所 {_OLD_ADDR} {_NEW_ADDR} 2022年01月05日\n"
        "3 法定代表人 虚构甲 虚构乙 2023年05月10日"
    )
    fields = _anchor_and_guard(_old_values_from("电梯安装合同.pdf"), [_OLD_CONTRACT, qcc])
    assert fields["defendant_address"]["value"] is None
    assert fields["defendant_legal_rep"]["value"] is None


def test_approval_address_in_change_table_without_section_title_dropped():
    # 变更表前面没有「变更信息 / 变更记录」栏目标题、只有表头（代码评审给出的版式）：从表头起整段排除。
    # 值取自审批表的旧地址在这里命中 → 清空、挪到参考地址，不推被告住所地法院
    approval = _file("AH9000001虚构建设有限公司诉讼审批表.pdf", "审批表", f"买方单位地址\n{_OLD_ADDR}")
    qcc = _registry(f"变更日期 变更项目 变更前内容 变更后内容\n2024-01-01 住所 {_OLD_ADDR} {_NEW_ADDR}")
    fields = {"defendant_address": {"value": _OLD_ADDR, "src": "《AH9000001虚构建设有限公司诉讼审批表.pdf》买方单位地址"}}
    _anchor_and_guard(fields, [approval, qcc])
    assert fields["defendant_address"]["value"] is None
    assert fields["defendant_address_ref"]["value"] == _OLD_ADDR
    assert "审批表" in fields["defendant_address_ref"]["src"]
    court, _ = _defendant_seat_court(fields, "约定被告所在地法院")
    assert court is None


def test_current_values_in_basic_info_after_change_table_kept():
    # 变更信息在前、基本信息在后：「基本信息」标题结束变更信息栏，后面的当前登记值照留
    f = _current_values_kept(
        f"变更信息\n序号 变更事项 变更前内容 变更后内容\n1 住所 {_OLD_ADDR} {_NEW_ADDR}\n"
        f"基本信息\n法定代表人：虚构乙\n注册地址：{_NEW_ADDR}"
    )
    assert f["defendant_address"]["value"] == _NEW_ADDR
    assert f["defendant_legal_rep"]["value"] == "虚构乙"


def test_former_name_is_not_history():
    # 「曾用名」说的是企业名称：为空、紧挨注册地址时，当前住址照留；「曾用住所」仍算历史
    f = _current_values_kept(
        f"登记机关 虚构市市场监督管理局\n曾用名\n注册地址 {_NEW_ADDR}\n法定代表人 虚构乙\n经营范围 电梯安装"
    )
    assert f["defendant_address"]["value"] == _NEW_ADDR
    assert not registry_current_hit("defendant_address", _OLD_ADDR, f"曾用住所 {_OLD_ADDR}")


def _current_values_kept(text: str) -> dict:
    fields = {
        "defendant_address": {"value": _NEW_ADDR, "src": "《被告企查查信息.pdf》第1页住所"},
        "defendant_legal_rep": {"value": "虚构乙", "src": "《被告企查查信息.pdf》第1页法定代表人"},
    }
    return _anchor_and_guard(fields, [_registry(text)])


def test_label_and_value_on_separate_lines_kept():
    f = _current_values_kept(f"法定代表人\n虚构乙\n住所\n{_NEW_ADDR}")
    assert f["defendant_address"]["value"] == _NEW_ADDR
    assert f["defendant_legal_rep"]["value"] == "虚构乙"


def test_screenshot_avatar_char_between_label_and_name_kept():
    # 企查查截图识别时，头像里的姓氏单字夹在「法定代表人」和姓名之间
    f = _current_values_kept(f"法定代表人\n虚\n虚构乙\n关联企业 5\n地址 {_NEW_ADDR}")
    assert f["defendant_legal_rep"]["value"] == "虚构乙"
    assert f["defendant_address"]["value"] == _NEW_ADDR


def test_column_extracted_table_address_kept_but_legal_rep_dropped():
    # 按列抽取的表格（标签一列、值一列）：住址不看标签，照留；
    # 法定代表人离标签太远认不出是现任，清空（接受的误清：宁可律师手填，也不把股东栏里的人当法代）
    f = _current_values_kept(f"法定代表人\n注册地址\n登记状态\n虚构乙\n{_NEW_ADDR}\n存续")
    assert f["defendant_address"]["value"] == _NEW_ADDR
    assert f["defendant_legal_rep"]["value"] is None


def test_business_premises_address_kept():
    # 分公司营业执照写「营业场所」，不是「住所」：住址照留
    f = _current_values_kept(f"营业场所 {_NEW_ADDR}\n法定代表人 虚构乙")
    assert f["defendant_address"]["value"] == _NEW_ADDR


# 被告住址只是工商登记地址的前半截（#232）：合同写「虚构路1号」，工商登记是「虚构路1号3幢501室」→ 值保留、标待核实
_TRUNCATED_NOTE_WORDS = "后面还有内容"


def _address_from_contract(registry_text: str, name: str | None = None) -> dict:
    fields = {"defendant_address": {"value": _ADDR, "src": "《电梯安装合同.pdf》第1页甲方注册地址"}}
    if name is not None:
        fields["defendant_name"] = {"value": name, "src": "《电梯安装合同.pdf》第1页甲方"}
    return _anchor_and_guard(fields, [_CONTRACT, _registry(registry_text)])


@pytest.mark.parametrize(
    "tail",
    [
        "3幢501室", "2栋", "501室", "8号楼", "2单元", "12层", "3楼", "A座1201室", "三幢501室", "一单元", "-3", "之一",
        "第三幢", "附1号",
    ],
)
def test_registry_address_with_tail_kept_but_flagged(tail):
    f = _address_from_contract(f"法定代表人 虚构甲\n住所 {_ADDR}{tail}\n经营范围 电梯安装")
    node = f["defendant_address"]
    assert node["value"] == _ADDR
    assert _TRUNCATED_NOTE_WORDS in node["src"] and "待核实" in node["src"]
    assert "defendant_address_ref" not in f


@pytest.mark.parametrize(
    "after", ["\n经营范围 一般项目：电梯销售", "（自主申报）", " 附近企业 查看地图", "\n统一社会信用代码 91990000MA0000042J", "。"]
)
def test_registry_address_followed_by_next_label_not_flagged(after):
    # 标签挡在中间（住所栏后面是「经营范围」）、「（自主申报）」后缀、企查查的「附近企业」：不算续接
    f = _address_from_contract(f"住所 {_ADDR}{after}\n法定代表人 虚构甲")
    assert f["defendant_address"]["value"] == _ADDR
    assert _TRUNCATED_NOTE_WORDS not in f["defendant_address"]["src"]


def test_code_count_mark_on_other_field_still_anchored():
    # 「（代码计数）」只对代码写计数说明的台数字段跳过核对；模型照抄到别的字段的出处里，照样回原文核对
    fields = {
        "total_amount": {"value": "999999", "src": f"《电梯安装合同.pdf》第1页{CODE_COUNT_MARK}"},
        "defendant_address": {"value": _ADDR, "src": f"《被告企查查信息.pdf》第1页住所{CODE_COUNT_MARK}"},
    }
    _anchor_and_guard(fields, [_CONTRACT, _QCC_OTHER])
    assert fields["total_amount"]["value"] == "999999"
    assert "原文未找到，待核实" in fields["total_amount"]["src"]
    # 值只在合同里：照常按工商材料判定清空，合同地址挪进参考地址
    assert fields["defendant_address"]["value"] is None
    assert fields["defendant_address_ref"]["value"] == _ADDR


def test_registry_address_tail_across_line_break_flagged():
    # 截图识别把「3幢501室」断到下一行：去空白后照样算续接
    f = _address_from_contract(f"住所 {_ADDR}\n3幢501室\n法定代表人 虚构甲")
    assert _TRUNCATED_NOTE_WORDS in f["defendant_address"]["src"]


def test_complete_hit_on_same_page_wins_over_prefix():
    # 同一页上另有一处后面没有续接（如登记机关栏下方的「通信地址」）：按完整命中，不标
    f = _address_from_contract(f"住所 {_ADDR}3幢501室\n通信地址 {_ADDR}\n法定代表人 虚构甲")
    assert f["defendant_address"]["value"] == _ADDR
    assert _TRUNCATED_NOTE_WORDS not in f["defendant_address"]["src"]


def test_truncated_flag_is_idempotent_and_cleared_on_complete_hit():
    files = [_CONTRACT, _registry(f"住所 {_ADDR}3幢501室\n法定代表人 虚构甲")]
    fields = _anchor_and_guard(
        {"defendant_address": {"value": _ADDR, "src": "《电梯安装合同.pdf》第1页甲方注册地址"}}, files
    )
    once = copy.deepcopy(fields)
    _anchor_and_guard(fields, files)
    assert fields == once
    assert fields["defendant_address"]["src"].count(_TRUNCATED_NOTE_WORDS) == 1
    # 补上完整的工商材料页后再跑：不再标
    _anchor_and_guard(fields, [*files, _file("被告营业执照.pdf", "未知", f"住所 {_ADDR}\n法定代表人 虚构甲")])
    assert _TRUNCATED_NOTE_WORDS not in fields["defendant_address"]["src"]


def test_registry_current_hit_kinds():
    assert registry_current_hit("defendant_address", _ADDR, f"住所 {_ADDR}\n成立日期") == "complete"
    assert registry_current_hit("defendant_address", _ADDR, f"住所 {_ADDR}5号楼") == "truncated"
    assert registry_current_hit("defendant_address", _ADDR, "住所 虚构市乙区另一路9号") is None
    # 法定代表人不看续接：姓名后面总紧接下一栏的字（姓名前缀是已知遗留）
    assert registry_current_hit("defendant_legal_rep", "虚构甲", "法定代表人 虚构甲东\n住所") == "complete"


def test_truncated_registry_address_flagged_in_complaint():
    # 审核页与起诉状都按出处里的「待核实」提醒：被告住址写成「⚠️ 待核实：……」
    from app.services.complaint_renderer import render_complaint
    from app.services.derived_fields import apply_derived_fields

    f = _address_from_contract(f"住所 {_ADDR}3幢501室\n法定代表人 虚构甲")
    apply_derived_fields(f)
    assert f"⚠️ 待核实：{_ADDR}" in render_complaint(f)


# 他人的工商材料（#232）：工商材料那一页要按字面写着被告名称，才算被告的登记信息
_DEFENDANT = "虚构建设有限公司"


def test_registry_page_without_defendant_name_dropped():
    # 律师上传的是原告 / 第三方的企查查：页上没有被告名称 → 不算被告登记信息，清空，住址挪到参考地址
    third_party = _file("虚构总包企查查信息.pdf", "未知", f"企业名称 虚构总包工程有限公司\n法定代表人 虚构甲\n住所 {_ADDR}")
    fields = {
        "defendant_name": {"value": _DEFENDANT, "src": "《电梯安装合同.pdf》甲方"},
        "defendant_address": {"value": _ADDR, "src": "《虚构总包企查查信息.pdf》第1页住所"},
        "defendant_legal_rep": {"value": "虚构甲", "src": "《虚构总包企查查信息.pdf》第1页法定代表人"},
    }
    _anchor_and_guard(fields, [_CONTRACT, third_party])
    assert fields["defendant_address"]["value"] is None
    assert fields["defendant_legal_rep"]["value"] is None
    assert fields["defendant_address_ref"]["value"] == _ADDR


def test_registry_page_with_defendant_name_kept():
    # 被告名称按字面（NFKC、去空白）出现：全角括号、断行都认
    name = "虚构建设（集团）有限公司"
    qcc = _registry(f"企业名称 虚构建设(集团)\n有限公司\n法定代表人 虚构甲\n住所 {_ADDR}")
    fields = {
        "defendant_name": {"value": name, "src": "《电梯安装合同.pdf》甲方"},
        "defendant_address": {"value": _ADDR, "src": "《被告企查查信息.pdf》第1页住所"},
        "defendant_legal_rep": {"value": "虚构甲", "src": "《被告企查查信息.pdf》第1页法定代表人"},
    }
    _anchor_and_guard(fields, [qcc])
    assert fields["defendant_address"]["value"] == _ADDR
    assert fields["defendant_legal_rep"]["value"] == "虚构甲"


def test_defendant_name_checked_per_page():
    # 同一份企查查导出两页：被告名称只在第 1 页，第 2 页（另一家公司的信息）上的值不算
    qcc = {"filename": "企查查导出.pdf", "identified_type": "未知", "is_scanned": False, "text": "",
           "pages": [{"page": 1, "text": f"企业名称 {_DEFENDANT}\n住所 {_NEW_ADDR}"},
                     {"page": 2, "text": f"企业名称 虚构关联有限公司\n法定代表人 虚构甲\n住所 {_ADDR}"}]}
    fields = {
        "defendant_name": {"value": _DEFENDANT, "src": "《电梯安装合同.pdf》甲方"},
        "defendant_address": {"value": _ADDR, "src": "《企查查导出.pdf》第2页住所"},
        "defendant_legal_rep": {"value": "虚构甲", "src": "《企查查导出.pdf》第2页法定代表人"},
    }
    _anchor_and_guard(fields, [qcc])
    assert fields["defendant_address"]["value"] is None
    assert fields["defendant_legal_rep"]["value"] is None


@pytest.mark.parametrize("name_node", [None, {"value": None, "src": ""}, {"value": "  ", "src": ""}])
def test_missing_defendant_name_keeps_existing_behaviour(name_node):
    # 被告名称没抽到：不按名称判（不因此多清空），工商材料上的当前登记值照留
    fields = {
        "defendant_address": {"value": _ADDR, "src": "《被告企查查信息.pdf》第1页住所"},
        "defendant_legal_rep": {"value": "虚构甲", "src": "《被告企查查信息.pdf》第1页法定代表人"},
    }
    if name_node is not None:
        fields["defendant_name"] = name_node
    _anchor_and_guard(fields, [_QCC_SAME])
    assert fields["defendant_address"]["value"] == _ADDR
    assert fields["defendant_legal_rep"]["value"] == "虚构甲"


def test_value_not_found_in_materials_dropped():
    # 原文未找到（候选为空）：哪怕出处写企查查也清空
    fields = {"defendant_address": {"value": "虚构市丁区不存在路8号", "src": "《被告企查查信息.pdf》第1页住所"}}
    _anchor_and_guard(fields, [_CONTRACT, _QCC_OTHER])
    assert fields["defendant_address"]["value"] is None


def test_lawyer_written_and_unanchored_values_untouched():
    lawyer = {"value": _ADDR, "src": "律师人工确认修改", "source_file": "电梯安装合同.pdf",
              "source_candidates": ["电梯安装合同.pdf"], "verified": True}
    unanchored = {"value": "虚构甲", "src": "《电梯安装合同.pdf》法定代表人"}  # 还没锚定：等锚定后的那次
    fields = {"defendant_address": dict(lawyer), "defendant_legal_rep": dict(unanchored)}
    apply_registry_source_guard(fields, [_CONTRACT])
    assert fields == {"defendant_address": lawyer, "defendant_legal_rep": unanchored}


def test_existing_reference_not_overwritten_and_idempotent():
    fields = {
        "defendant_address": {"value": _ADDR, "src": "《电梯安装合同.pdf》第1页甲方注册地址"},
        "defendant_address_ref": {"value": "虚构市丙区审批路3号", "src": "《AH9000001虚构建设有限公司诉讼审批表.pdf》买方单位地址"},
    }
    files = [_CONTRACT, _APPROVAL]
    _anchor_and_guard(fields, files)
    assert fields["defendant_address"]["value"] is None
    assert fields["defendant_address_ref"]["value"] == "虚构市丙区审批路3号"
    once = copy.deepcopy(fields)
    apply_registry_source_guard(fields, files)
    assert fields == once


def test_rule_guards_leave_defendant_fields_to_anchored_check():
    # 锚定前的把关不再按模型自报的出处判断被告住址（出处会被锚定改写）
    fields = {"defendant_address": {"value": _ADDR, "src": "《AH9000001虚构建设有限公司诉讼审批表.pdf》买方单位地址"}}
    apply_rule_guards(fields, [])
    assert fields["defendant_address"]["value"] == _ADDR


def test_extract_node_drops_contract_address_cited_as_registry(monkeypatch):
    # 经抽取节点：模型出处写企查查、值在合同 → 被告住址留空，不推被告住所地法院
    monkeypatch.setattr(nodes_mod, "chat", AsyncMock(return_value={
        "defendant_address": {"value": _ADDR, "src": "《被告企查查信息.pdf》第1页住所"},
        "defendant_legal_rep": {"value": "虚构甲", "src": "《被告企查查信息.pdf》第1页法定代表人"},
    }))
    files = [copy.deepcopy(_CONTRACT), copy.deepcopy(_QCC_OTHER)]
    f = asyncio.run(nodes_mod.extract_node({"files": files, "checklist": {}}))["extracted_fields"]
    assert f["defendant_address"]["value"] is None
    assert f["defendant_legal_rep"]["value"] is None
    assert f["defendant_address_ref"]["value"] == _ADDR
    court, note = _defendant_seat_court(f, "约定被告所在地法院")
    assert court is None and "工商登记" in note


def test_ocr_augment_reanchor_tie_with_registry_kept(monkeypatch):
    # 抽取时只有企查查命中；按需读出扫描合同、合同写着同一地址，重新锚定后并列 → 不误清
    fields = {
        "defendant_address": {"value": _ADDR, "src": "《被告企查查信息.pdf》第1页住所"},
        "payment_clause_text": {"value": None, "src": ""},
    }
    qcc = copy.deepcopy(_QCC_SAME)
    enrich_provenance(fields, [qcc])
    apply_registry_source_guard(fields, [qcc])
    assert fields["defendant_address"]["source_file"] == "被告企查查信息.pdf"

    async def fake_ocr(_pdf, n):
        return f"{_CONTRACT_TEXT}\n第三条 付款方式：验收后支付至100%" if n == 1 else "第八条 其他"

    monkeypatch.setattr(nodes_mod, "ocr_page", AsyncMock(side_effect=fake_ocr))
    monkeypatch.setattr(nodes_mod, "chat", AsyncMock(return_value={
        "payment_clause_text": {"value": "验收后支付至100%", "src": "《扫描合同.pdf》第三条"},
    }))
    scanned = {"filename": "扫描合同.pdf", "identified_type": "合同", "is_scanned": True, "text": "", "pages": [],
               "page_count": 2, "file_id": file_store.put(b"%PDF-fake")}
    state = {"extracted_fields": fields, "files": [qcc, scanned]}
    f = asyncio.run(nodes_mod.ocr_augment_node(state))["extracted_fields"]
    assert set(f["defendant_address"]["source_candidates"]) == {"被告企查查信息.pdf", "扫描合同.pdf"}
    assert f["defendant_address"]["value"] == _ADDR




def test_payment_summary_marked_ai():
    fields = {
        "payment_clause_summary": {
            "value": "安装完成后付60%",
            "src": "《合同.pdf》第二十八章",
        }
    }
    apply_rule_guards(fields, [])
    apply_rule_guards(fields, [])  # 幂等
    assert fields["payment_clause_summary"]["src"].count("AI 归纳，待核实") == 1


def test_retention_pauses_then_sets_ratio(monkeypatch):
    extracted = {
        "retention_ratio": {"value": "5%", "src": "《合同》"},
        "retention_clause_text": {
            "value": "质保期满一年支付2%，满二年支付3%",
            "src": "《合同》",
        },
        "retention_unpaid_amount": {"value": "0.00元", "src": "《审批表》"},
    }
    monkeypatch.setattr(
        nodes_mod,
        "chat",
        AsyncMock(side_effect=[extracted]),
    )
    state = asyncio.run(run_analyze([{"filename": "审批表.pdf", "text": "x"}], True))
    assert state.pending is not None
    assert state.pending.kind == "confirm"
    assert state.pending.field_keys == ["payable_ratio"]
    assert state.pending.options == ["100%", "97%", "95%"]
    assert state.pending.option_notes["95%"] == "不含质保金"
    assert "0.00元" in state.pending.question

    resumed = asyncio.run(run_resume(state.run_id, {"payable_ratio": "97%"}))
    assert resumed.pending is None
    assert resumed.extracted_fields["payable_ratio"]["value"] == "97%"


def test_no_retention_no_pause(monkeypatch):
    extracted = {"retention_ratio": {"value": "无", "src": "《合同》"}}
    monkeypatch.setattr(
        nodes_mod,
        "chat",
        AsyncMock(side_effect=[extracted]),
    )
    state = asyncio.run(run_analyze([{"filename": "审批表.pdf", "text": "x"}], True))
    assert state.pending is None
    assert state.extracted_fields["payable_ratio"]["value"] == "100%"


def test_contacts_source_rule_lives_in_extraction_prompt():
    # 联系人取哪一栏没有代码把关，只靠抽取提示词：取审批表「联系人」「联系电话」，不取「甲方收款联系人」
    # （律师未明确，待确认单（十一）第 17 题）。改提示词时这条规则不能丢
    from app.services.prompt_loader import read_template

    line = next(ln for ln in read_template("prompt-a-extract.md").splitlines() if ln.startswith("- `contacts`"))
    assert "审批表「联系人」「联系电话」" in line and "不取「甲方收款联系人」" in line


def test_defendant_address_ref_prompt_says_reference_only():
    # 参考地址只在审核页供律师参考、不推断法院（确认单（九）第 2 题选 C）；被告住址只取工商登记信息（确认单第 5 题）。
    # 提示词曾写「只供系统推断被告所在地法院」，与规则相反
    from app.services.prompt_loader import read_template

    lines = read_template("prompt-a-extract.md").splitlines()
    ref = next(ln for ln in lines if ln.startswith("- `defendant_address_ref`"))
    assert "只在审核页供律师参考，不写进起诉状、也不用来推断法院" in ref and "推断被告所在地法院" not in ref
    rep = next(ln for ln in lines if ln.startswith("- `defendant_legal_rep` / `defendant_address`"))
    assert "只取企查查、爱企查、启信宝等工商查询结果或截图" in rep and "填进 `defendant_address_ref`" in rep


def test_acceptance_date_from_approval_marked_uncertain():
    from app.services.extraction import apply_rule_guards

    fields = {
        "acceptance_latest_date": {"value": "2022年12月26日", "src": "《审批表.pdf》政府验收时间"}
    }
    apply_rule_guards(fields, [])
    assert "待核实" in fields["acceptance_latest_date"]["src"]


def test_report_numbers_with_parentheses_are_counted():
    # 检验机构编号带括号（「WJ-TJ(3110)-2023-01211」）：之前不认括号，20 份报告一份都数不出来
    from app.services.extraction import count_acceptance_units

    text = "\n".join(
        f"电梯监督检验报告\n报告编号：XX-TJ(3110)-2023-{n:05d}\n设备品种" for n in range(1, 4)
    ) + "\n报告编号：XX-TJ（3110）-2024-00001\n"
    counted = count_acceptance_units(
        [{"identified_type": "验收报告", "filename": "报告.pdf", "text": text}]
    )
    assert counted is not None and counted[0] == 4


def test_acceptance_units_prefer_equipment_codes_over_report_numbers():
    # 文本里有设备代码就按不同设备代码数，台数不取报告编号数（2 个设备代码、3 个报告编号 → 仍是 2 台）；
    # 报告编号多于设备代码，可能有报告没认出设备代码：出处标可能不全、待核实（#209）
    from app.services.extraction import count_acceptance_units

    text = (
        "报告编号：XX-2024-00001\n设备代码：31104401002024000001\n"
        "报告编号：XX-2024-00002\n设备代码：31104401002024000002\n"
        "报告编号：XX-2024-00003\n"
    )
    counted = count_acceptance_units(
        [{"identified_type": "验收报告", "filename": "报告.pdf", "text": text}]
    )
    assert counted is not None and counted[0] == 2
    assert "按设备代码计数" in counted[1]
    assert "可能不全，待核实" in counted[1]
    assert "《报告.pdf》报告编号 3 个、设备代码 2 个" in counted[1]


def _report_file(name: str, text: str) -> dict:
    return {"identified_type": "验收报告", "filename": name, "text": text}


def test_acceptance_units_codes_match_report_numbers_no_hint():
    # 每份报告的报告编号与设备代码一一对应（封面、首页各写一次同一编号）：不提示
    from app.services.extraction import count_acceptance_units

    files = [
        _report_file(f"报告{n}.pdf", f"报告编号：XX-2024-0000{n}\n设备代码：3110440100202400000{n}\n报告编号：XX-2024-0000{n}\n")
        for n in (1, 2)
    ]
    counted = count_acceptance_units(files)
    assert counted == (2, "《报告1.pdf》、《报告2.pdf》按设备代码计数：共 2 个不同设备代码（代码计数）")


def test_acceptance_units_hint_names_report_without_code():
    # 三份文字版报告分三个文件，第三份的设备代码行版式不同没认出：台数仍按设备代码 2 台，点名第三份
    from app.services.extraction import count_acceptance_units

    files = [
        _report_file("报告1.pdf", "报告编号：XX-2024-00001\n设备代码：31104401002024000001"),
        _report_file("报告2.pdf", "报告编号：XX-2024-00002\n设备代码：31104401002024000002"),
        _report_file("报告3.pdf", "报告编号：XX-2024-00003\n设备注册代码 3110 4401 0020 2400 0003"),
    ]
    qty, src = count_acceptance_units(files)
    assert qty == 2
    assert src.endswith("；《报告3.pdf》报告编号 1 个、设备代码 0 个，有报告没认出设备代码，台数可能不全，待核实")
    assert "报告1.pdf》报告编号" not in src


def test_report_gap_note_parenthesized():
    # 汇总出处里括在对应那一项后面用（nodes._count_acceptance）：有提示加全角括号，没提示仍是空串
    from app.services.extraction import report_gap_note
    from app.services.text_report_ids import read_text_reports

    uncoded = [_report_file("报告1.pdf", "报告编号：XX-2024-00001\n设备代码：31104401002024000001\n报告编号：XX-2024-00002")]
    gaps = read_text_reports(uncoded).gaps
    plain = report_gap_note(gaps)
    assert plain.endswith("台数可能不全，待核实")
    assert report_gap_note(gaps, parenthesized=True) == f"（{plain}）"
    matched = [_report_file("报告1.pdf", "报告编号：XX-2024-00001\n设备代码：31104401002024000001")]
    assert report_gap_note(read_text_reports(matched).gaps, parenthesized=True) == ""


def test_acceptance_units_hint_ignores_bracket_width():
    # 同一报告编号在封面写半角括号、首页写全角括号：算一个编号，不提示
    from app.services.extraction import count_acceptance_units

    text = "报告编号：WJ-TJ(3110)-2023-01211\n设备代码：31104401002024000001\n报告编号：WJ-TJ（3110）-2023-01211"
    qty, src = count_acceptance_units([_report_file("报告.pdf", text)])
    assert qty == 1 and "待核实" not in src


def test_acceptance_units_report_numbers_with_spaces():
    # 文字版编号横杠旁边带空格（#607）：不截成同一个「XN-TJ-2023」；同一编号带不带空格算一个；后面的页码不并进来
    from app.services.extraction import count_acceptance_units

    text = (
        "报告编号：XN-TJ-2023 -42581\n报告编号：XN-TJ-2023 - 69866 - 1 -\n报告编号：XN-TJ-2023 -75045\n- 2 -\n"
        "报告编号：XN-TJ-2023-42581\n31104401002024000001"
    )
    qty, src = count_acceptance_units([_report_file("报告.pdf", text)])
    assert qty == 3 and "共 3 个不同报告编号" in src


@pytest.mark.parametrize("page", ["-{}", "- {}-8", "- P{}"])
def test_acceptance_units_page_numbers_after_report_number(page):
    # 一份 8 页的报告，每页同一编号、同一行后面跟页码：页码不并进编号，数一台；有设备代码时也不误提醒「可能不全」
    from app.services.extraction import count_acceptance_units

    text = "\n".join(f"报告编号：XN-TJ-2023-00036 {page.format(n)}\n检验项目及其内容" for n in range(1, 9))
    qty, src = count_acceptance_units([_report_file("报告.pdf", text)])
    assert qty == 1 and "共 1 个不同报告编号" in src
    qty, src = count_acceptance_units([_report_file("报告.pdf", f"{text}\n设备代码：31104401002024000001")])
    assert qty == 1 and "可能不全" not in src


def test_acceptance_units_short_serials_with_several_spaces_not_counted():
    # 几处空格、末段两位数：数不出台数、交律师核实，不截成同一个编号写 1 台
    from app.services.extraction import count_acceptance_units

    text = "\n".join(f"报告编号：XN - TJ - 2023 - {n}" for n in range(36, 40))
    assert count_acceptance_units([_report_file("报告.pdf", text)]) is None


@pytest.mark.parametrize("blank", ["- 20230601", "- - 20230601"])
def test_acceptance_units_blank_report_number_not_joined_with_next_value(blank):
    # 编号栏空着、只印「-」：后面的数字不是编号
    from app.services.extraction import count_acceptance_units

    assert count_acceptance_units([_report_file("报告.pdf", f"报告编号：{blank}")]) is None


def test_acceptance_units_hint_with_spaced_report_numbers():
    # 编号带空格时照样比得出「报告编号多于设备代码」（以前截成一个编号，漏提醒）；
    # 同一编号封面带空格、首页不带，不算两个，不误提醒
    from app.services.extraction import count_acceptance_units

    code = "设备代码：31104401002024000001"
    qty, src = count_acceptance_units(
        [_report_file("报告.pdf", f"报告编号：XN-TJ-2023 -42581\n{code}\n报告编号：XN-TJ-2023 -75045")]
    )
    assert qty == 1 and "《报告.pdf》报告编号 2 个、设备代码 1 个" in src
    qty, src = count_acceptance_units(
        [_report_file("报告.pdf", f"报告编号：XN-TJ-2023- 42581\n{code}\n报告编号：XN-TJ-2023-42581")]
    )
    assert qty == 1 and "待核实" not in src


def test_acceptance_units_by_report_numbers_no_hint():
    # 一个设备代码都没认出：按报告编号计数，不提示
    from app.services.extraction import count_acceptance_units

    qty, src = count_acceptance_units([_report_file("报告.pdf", "报告编号：XX-2024-00001\n报告编号：XX-2024-00002")])
    assert qty == 2 and "按报告编号计数" in src and "待核实" not in src