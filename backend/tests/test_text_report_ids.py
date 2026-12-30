# 文字版验收报告取设备代码、报告编号（#611）：文字层不按版面顺序、标签和值分开时仍数得全，认不准的不当标识并提醒。虚构数据。
import pytest

from app.services.complaint_renderer import render_complaint
from app.services.derived_fields import apply_derived_fields
from app.services.extraction import apply_acceptance_count, count_acceptance_units
from app.services.text_report_ids import is_report_no, read_text_reports

_CREDIT = "91310000MA1K00000X"  # 施工单位的统一社会信用代码，每页都印
_LICENCE = "TS3399999-2099"  # 施工单位的许可证号，每页都印
_UNNUMBERED = "有报告没认出编号，台数可能不全，待核实"


def _file(*pages: str, name: str = "报告.pdf") -> dict:
    return {
        "identified_type": "验收报告", "filename": name, "is_scanned": False, "text": "\n\n".join(pages),
        "pages": [{"page": i + 1, "text": t} for i, t in enumerate(pages)],
    }


def _no(n: int) -> str:
    return f"TJ2099{n:06d}"


def _code(n: int) -> str:
    return f"3110999920990000{n:04d}"


def _no_before_label(n: int, *extra: str) -> str:
    """编号在标签前面、标签在页末（#611 第一种文字层）。"""
    return "\n".join([_no(n), "设备品种", "产品型号", "使用单位", "虚构置业有限公司", *extra, "监督检验报告", "报告编号："])


def _model_after_label(n: int, *extra: str) -> str:
    """标签后面接的是产品型号（#611 第二种文字层）。"""
    return "\n".join(["报告编号：", "1000XX-EN", "设备品种", "自动扶梯", _no(n), *extra, "监督检验报告"])


def _normal(n: int) -> str:
    return f"监督检验报告\n报告编号：{_no(n)}\n设备品种：曳引驱动乘客电梯\n施工单位许可证 {_LICENCE}"


def _qty(*files: dict) -> int | None:
    counted = count_acceptance_units(list(files))
    return counted[0] if counted else None


def test_seventeen_one_page_reports_all_counted():
    # 17 页 17 台，其中 4 页编号排在标签前面：以前数成 13 台；页末的标签也不把下一页的编号接过来
    pages = [_no_before_label(n, _LICENCE) if n % 5 == 0 or n == 17 else _normal(n) for n in range(1, 18)]
    qty, src = count_acceptance_units([_file(*pages)])
    assert qty == 17 and "共 17 个不同报告编号" in src and "待核实" not in src
    assert _qty(_file(*(_no_before_label(n) for n in range(1, 18)))) == 17
    assert _qty(*(_file(_no_before_label(n), name=f"{n}.pdf") for n in range(1, 18))) == 17


def test_two_escalator_reports_with_model_after_label():
    qty, src = count_acceptance_units([_file(_model_after_label(1), _model_after_label(2))])
    assert qty == 2 and "待核实" not in src


@pytest.mark.parametrize("page", [_no_before_label, _model_after_label])
def test_device_code_found_away_from_its_label(page):
    # 设备代码离开标签：按 20 位数字找，不取同页 18 位的信用代码、24 位的流水号
    pages = [page(n, "设备代码", "施工类别", _CREDIT, "209900000000000000000001", _code(n)) for n in range(1, 18)]
    read = read_text_reports([_file(*pages)])
    assert read.by_code and [i.device_code for i in read.ids] == [_code(n) for n in range(1, 18)]
    assert [i.report_no for i in read.ids] == [_no(n) for n in range(1, 18)]
    assert read.gaps == []


@pytest.mark.parametrize("after_label", [_CREDIT, "HGE1050ABCD", "13800000001", "TJ2099000001"])
def test_value_after_code_label_that_is_not_a_code(after_label):
    # 标签后面接的是信用代码、产品型号等：同页有 20 位数字就用它，没有就当没认出
    page = f"设备品种\n设备代码\n{after_label}\n"
    assert [i.device_code for i in read_text_reports([_file(page + _code(1))]).ids] == [_code(1)]
    assert read_text_reports([_file(page)]).ids == []


@pytest.mark.parametrize("numbers", [
    [_code(1), "20990000000000000009"],  # 分不清哪个是设备代码、哪个是防伪码
    [f"{_code(1)}9"],  # 21 位
    [f"A{_code(1)}"],
    ["3110 9999 2099 0000 0001"],  # 分组印刷，照旧不认（#209）
])
def test_uncertain_long_numbers_are_not_device_codes(numbers):
    page = "\n".join(["设备品种", "设备代码", "施工类别", *numbers])
    assert _qty(_file(page)) is None


def test_long_number_without_code_label_is_not_a_device_code():
    assert _qty(_file(f"设备品种\n{_code(1)}")) is None


def test_word_file_with_several_reports_on_one_page():
    # Word 不分页，几份报告的文字在同一页里：20 位数字不多于报告份数时都取
    text = "\n".join(f"设备品种\n设备代码\n施工类别\n{_code(n)}" for n in (1, 2, 3))
    assert _qty(_file(text)) == 3


@pytest.mark.parametrize("no", [
    "TJ2099000001", "XG-DTJ-2024-9001", "WJ-TJ(3110)-2023-01211", "WJ-TJ（3110）-2023-01211", "JD2024-009", "TJ2024(001)",
    "BBB222222", "330100-2023-00123",
    "JD2024", "XN-TJ-2023", "WJ-TJ(3110)",  # 停在空格处的，照旧算编号（#607 的决定）
])
def test_report_numbers_accepted(no):
    assert is_report_no(no)


@pytest.mark.parametrize("no", [
    "1000XX-EN", "HGE-1050", "HGE-1050-CO105", "HVF-2000-CO60", "WJ-TJ-", "------", "TJ2024(001",
    _CREDIT, _LICENCE, "T7001-2023", "TSGT7001-2023", "13800000001", "2024-05-01", "20240501", _code(1),
])
def test_values_that_are_not_report_numbers(no):
    assert not is_report_no(no)


@pytest.mark.parametrize("extra", [
    "JY2099000777",  # 另一个像编号的：分不清
    "",
])
def test_unclear_head_page_is_not_counted_and_flagged(extra):
    # 3 份里第 3 份认不准编号：不猜，台数按认出的写，点名文件、标待核实，审核页与起诉状都提醒
    bad = _no_before_label(3, extra) if extra else "设备品种\n产品型号\n报告编号："
    fields: dict = {}
    apply_acceptance_count(fields, [_file(_normal(1), _normal(2), bad)])
    node = fields["elevator_qty_by_acceptance"]
    assert node["value"] == 2
    assert node["src"].endswith(f"；《报告.pdf》报告首页 3 页、报告编号 2 个，{_UNNUMBERED}")
    apply_derived_fields(fields)
    assert fields["elevator_qty"]["src"].count("待核实") == 1
    assert "⚠️ 待核实：2台电梯均于" in render_complaint(fields)


def test_file_without_any_id_is_named():
    # 单独一份文件什么都没认出、别的文件认出了：以前没有任何提醒
    _, src = count_acceptance_units([_file(_normal(1)), _file("设备品种\n报告编号：", name="乙.pdf")])
    assert src.endswith(f"；《乙.pdf》没认出设备代码和报告编号，{_UNNUMBERED}")
    # 「设备品种」「设备代码」栏都没有的附表不是报告，不提醒
    assert "待核实" not in count_acceptance_units([_file(_normal(1)), _file("检验附表", name="乙.pdf")])[1]


def test_value_shared_by_different_heads_is_not_a_report_number():
    # 每份报告都印的同一个号（不认识的证书号）不当编号：否则 3 份数成 1 份还没有提醒
    pages = [f"设备品种\n使用单位 虚构{n}栋\nXK2099-000123\n报告编号：" for n in range(3)]
    assert _qty(_file(*pages)) is None
    qty, src = count_acceptance_units([_file(_normal(1), *pages)])
    assert qty == 1 and _UNNUMBERED in src


def test_same_page_uploaded_twice_counts_once():
    files = [_file(_no_before_label(1), name=f"{n}.pdf") for n in (1, 2)]
    assert _qty(*files) == 1


def test_value_of_another_label_is_not_the_report_number():
    page = "设备品种\n产品编号：HT2099123456\n报告编号：\n1000XX-EN"
    assert _qty(_file(page)) is None


def test_multi_page_reports_counted_once_each():
    # 封面有编号、首页只有产品编号：编号在封面上，不到首页其他位置去找，也不误提醒
    report = [
        lambda n: f"报告编号：{_no(n)}\n监督检验报告",
        lambda n: f"设备品种\n产品型号\nHT2099{n:06d}\n报告编号：",
        lambda n: f"检验结论：合格\n报告编号：{_no(n)}",
    ]
    qty, src = count_acceptance_units([_file(*(p(n) for n in (1, 2) for p in report))])
    assert qty == 2 and "待核实" not in src


def test_code_and_number_on_different_pages_are_paired():
    # 设备代码在首页、报告编号在后一页：台数按代码，编号配给代码，供与扫描件比对
    pages = [t for n in (1, 2) for t in (f"设备品种\n设备代码：{_code(n)}", f"检验结论\n报告编号：{_no(n)}")]
    read = read_text_reports([_file(*pages)])
    assert [tuple(i) for i in read.ids] == [(_code(1), _no(1)), (_code(2), _no(2))] and read.gaps == []


def test_code_label_at_page_end_and_value_on_next_page():
    assert _qty(_file("设备品种\n设备代码：", f"{_code(1)}\n检验结论")) == 1


def test_head_without_code_flagged_when_counting_by_code():
    # 一份只认出代码、一份只认出编号，个数一样多：台数仍按设备代码（#209），出处提醒
    qty, src = count_acceptance_units([_file(f"设备品种\n设备代码：{_code(1)}", _normal(2))])
    assert qty == 1
    assert src.endswith("；《报告.pdf》报告首页 2 页、设备代码 1 个，有报告没认出设备代码，台数可能不全，待核实")


def test_two_reasons_share_one_reminder():
    # 甲文件没认出设备代码、乙文件什么都没认出：两种原因并成一句，只写一个「待核实」
    files = [
        _file(f"设备品种\n设备代码：{_code(1)}\n报告编号：{_no(1)}", _normal(2), name="甲.pdf"),
        _file("设备品种\n报告编号：", name="乙.pdf"),
    ]
    qty, src = count_acceptance_units(files)
    assert qty == 1 and src.count("待核实") == 1
    assert src.endswith(
        "；《甲.pdf》报告编号 2 个、设备代码 1 个；《乙.pdf》没认出设备代码和报告编号，"
        "有报告没认出设备代码、有报告没认出编号，台数可能不全，待核实"
    )
