# 文字版验收报告取设备代码、报告编号（#611）：文字层不按版面顺序、标签和值分开时仍数得全，认不准的不当标识并提醒。虚构数据。
import pytest

from app.services.complaint_renderer import render_complaint
from app.services.derived_fields import apply_derived_fields
from app.services.extraction import apply_acceptance_count, count_acceptance_units
from app.services.text_report_ids import is_report_no, read_text_reports

_CREDIT = "91310000MA1K00000X"  # 施工单位的统一社会信用代码，每页都印
_LICENCE = "TS3399999-2099"  # 施工单位的许可证号，每页都印
_OTHER_20 = "20990000000000000009"  # 不是设备代码的 20 位数字：受理号、防伪码
_UNNUMBERED = "有报告没认出编号，台数可能不全，待核实"
_NO_CODE = "有报告没认出设备代码，台数可能不全，待核实"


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
def test_device_code_away_from_its_label_is_not_used(page):
    # 设备代码离开标签：不到别处找（防伪码、受理号也是 20 位数字），按报告编号数
    pages = [page(n, "设备代码", "施工类别", _CREDIT, "209900000000000000000001", _code(n)) for n in range(1, 18)]
    read = read_text_reports([_file(*pages)])
    assert not read.by_code and [tuple(i) for i in read.ids] == [(None, _no(n)) for n in range(1, 18)]
    assert read.gaps == []


@pytest.mark.parametrize("after_label", [_CREDIT, "HGE1050ABCD", "13800000001", "TJ2099000001"])
def test_value_after_code_label_that_is_not_a_code(after_label):
    # 标签后面接的是信用代码、产品型号等：当没认出，同页另有 20 位数字也不取
    page = f"设备品种\n设备代码\n{after_label}\n"
    assert read_text_reports([_file(page + _code(1))]).ids == []
    assert read_text_reports([_file(page)]).ids == []


@pytest.mark.parametrize("numbers", [
    [_code(1)],
    [_code(1), "20990000000000000009"],
    [f"{_code(1)}9"],  # 21 位
    [f"A{_code(1)}"],
    ["3110 9999 2099 0000 0001"],  # 分组印刷，照旧不认（#209）
])
def test_long_numbers_away_from_the_label_are_not_device_codes(numbers):
    page = "\n".join(["设备品种", "设备代码", "施工类别", *numbers])
    assert _qty(_file(page)) is None


def test_long_number_without_code_label_is_not_a_device_code():
    assert _qty(_file(f"设备品种\n{_code(1)}")) is None


def test_word_file_with_several_reports_on_one_page():
    # Word 不分页，几份报告的文字在同一页里：代码紧跟标签的都算，离开标签、又没有编号的数不出
    assert _qty(_file("\n".join(f"设备品种\n设备代码：{_code(n)}" for n in (1, 2, 3)))) == 3
    assert _qty(_file("\n".join(f"设备品种\n设备代码\n施工类别\n{_code(n)}" for n in (1, 2, 3)))) is None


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
    assert node["src"].endswith(f"；《报告.pdf》报告首页 3 份、报告编号 2 个，{_UNNUMBERED}")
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


def test_code_and_number_on_different_pages_are_not_paired():
    # 设备代码在首页、报告编号在后一页：台数按代码，不提醒；编号可能是另一份报告的，不配给代码
    pages = [t for n in (1, 2) for t in (f"设备品种\n设备代码：{_code(n)}", f"检验结论\n报告编号：{_no(n)}")]
    read = read_text_reports([_file(*pages)])
    assert [tuple(i) for i in read.ids] == [(_code(1), None), (_code(2), None)] and read.gaps == []


def test_code_label_at_page_end_and_value_on_next_page():
    assert _qty(_file("设备品种\n设备代码：", f"{_code(1)}\n检验结论")) == 1


def test_head_without_code_flagged_when_counting_by_code():
    # 一份只认出代码、一份只认出编号，个数一样多：台数仍按设备代码（#209），出处提醒
    qty, src = count_acceptance_units([_file(f"设备品种\n设备代码：{_code(1)}", _normal(2))])
    assert qty == 1
    assert src.endswith("；《报告.pdf》报告首页 2 份、首页上的设备代码 1 个，有报告没认出设备代码，台数可能不全，待核实")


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


@pytest.mark.parametrize("page", [_no_before_label, _normal])
@pytest.mark.parametrize("total", [3, 17])
def test_same_long_number_on_every_report_is_not_a_device_code(page, total):
    # 每份都印的同一个受理号不当设备代码：以前 17 台数成 1 台，编号全部不用。不像电梯的设备代码，也不提醒
    pages = [f"{page(n)}\n设备代码\n施工类别\n{_OTHER_20}\n监督检验报告" for n in range(1, total + 1)]
    qty, src = count_acceptance_units([_file(*pages)])
    assert qty == total and "待核实" not in src


def test_same_long_number_without_any_report_number_counts_nothing():
    pages = [f"设备品种 {n}栋\n设备代码\n施工类别\n{_OTHER_20}\n报告编号：" for n in range(3)]
    assert _qty(_file(*pages)) is None


@pytest.mark.parametrize("pages", [
    # 10 份按编号数得全，只有 1 份页上另有 20 位数字
    [*(_normal(n) for n in range(1, 10)), f"{_normal(10)}\n设备代码\n施工类别\n{_OTHER_20}"],
    # 17 份的设备代码都离开标签，1 份页上另有 20 位数字
    [f"{_normal(n)}\n设备代码\n施工类别\n{_code(n)}" + (f"\n{_OTHER_20}" if n == 17 else "") for n in range(1, 18)],
])
def test_long_numbers_on_some_reports_do_not_change_the_count(pages):
    qty, src = count_acceptance_units([_file(*pages)])
    assert qty == len(pages) and "按报告编号计数" in src and "待核实" not in src


def _coded_report(n: int) -> list[str]:
    """首页写明设备代码；续页也有「设备代码」栏，值不在旁边，页上另有一个 20 位防伪码。"""
    return [
        f"设备品种：曳引\n设备代码：{_code(n)}\n报告编号：{_no(n)}",
        f"检验项目\n设备代码\n检验结论\n防伪码 2099000000000000{n:04d}\n报告编号：{_no(n)}",
    ]


@pytest.mark.parametrize("pages, expected", [
    (_coded_report(1), 1),
    ([*_coded_report(1), *_coded_report(2)], 2),
    # 没有首页栏，写明设备代码的那一页够用
    ([f"设备代码：{_code(1)}\n报告编号：{_no(1)}", f"设备代码\n检验结论\n防伪码 {_OTHER_20}"], 1),
])
def test_long_number_on_other_pages_is_not_a_device_code(pages, expected):
    qty, src = count_acceptance_units([_file(*pages)])
    assert qty == expected and "待核实" not in src


@pytest.mark.parametrize("pages", [
    # 甲报告的续页只有设备代码，乙报告的首页只有编号：应是 2 台，认不准，按认出的写
    [f"监督检验报告\n设备代码：{_code(1)}\n检验结论 合格", _normal(2)],
    # 同一份报告，设备代码只印在封面上：和上一种分不清，多一个提醒
    [f"监督检验报告\n设备代码：{_code(1)}", _normal(1)],
    [f"设备代码：{_code(1)}\n报告编号：{_no(1)}", f"设备品种\n设备代码\n防伪码 {_OTHER_20}\n报告编号：{_no(1)}"],
])
def test_code_on_another_page_does_not_explain_a_head_without_code(pages):
    # 首页没有设备代码、别的页上有：不当成一定是同一份，台数照认出的写并提醒
    qty, src = count_acceptance_units([_file(*pages)])
    assert qty == 1 and src.endswith(f"；《报告.pdf》报告首页 1 份、首页上的设备代码 0 个，{_NO_CODE}")


def test_table_style_code_without_head_is_counted():
    # 没有「设备品种」栏的表格写法（扫描件退回按代码计数时也走这里）：照旧认得出（修复前也通过）
    assert _qty(_file(f"| 设备代码 | {_code(1)} |\n| 报告编号 | {_no(1)} |")) == 1


def test_word_file_missing_a_report_number_is_flagged():
    # 三份报告在一个 Word 里（一页）：按「设备品种」栏的个数比，认出的少就提醒
    blank = "\n".join([_normal(1), _normal(2), "设备品种：曳引\n报告编号：/"])
    ahead = "\n".join(_no_before_label(n) for n in (1, 2, 3))
    for text in (blank, ahead):
        qty, src = count_acceptance_units([_file(text, name="报告.docx")])
        assert qty == 2
        assert src.endswith(f"；《报告.docx》报告首页 3 份、报告编号 2 个，{_UNNUMBERED}")


def test_word_file_with_one_labelled_code_is_flagged():
    # 三份里只有 1 份的代码紧跟标签（在页末、值在下一页的也算），2 份分开：按认出的写 1 台，提醒律师
    apart = "\n".join(f"设备品种\n设备代码\n施工类别\n{_code(n)}" for n in (2, 3))
    for pages in ([f"设备品种\n设备代码：{_code(1)}\n{apart}"], [f"{apart}\n设备品种\n设备代码：", f"{_code(1)}\n检验结论"]):
        qty, src = count_acceptance_units([_file(*pages, name="报告.docx")])
        assert qty == 1 and src.endswith(f"；《报告.docx》报告首页 3 份、首页上的设备代码 1 个，{_UNNUMBERED}")


@pytest.mark.parametrize("pages, shared", [
    ([f"报告编号：\n{no}\n设备品种\n自动扶梯\n{_no(n)}" for n in range(1, total + 1)], no)
    for no, total in [("HT2099-0012", 3), ("HGE-10500-CO", 2), ("GB16899-2011", 2)]  # 合同号、产品型号、标准号
] + [
    ([_normal(1), f"设备品种：曳引\n与 {_no(1)} 同批\n报告编号："], _no(1)),  # 正文提到另一份的编号
])
@pytest.mark.parametrize("one_file", [True, False])
def test_number_shared_by_different_heads_is_flagged(pages, shared, one_file):
    # 几份报告的首页认出同一个编号：说不清是不是同一份，台数照认出的写，提醒律师
    files = [_file(*pages)] if one_file else [_file(p, name=f"{i}.pdf") for i, p in enumerate(pages)]
    qty, src = count_acceptance_units(files)
    assert qty == 1 and src.endswith(f"报告编号 {shared} 印在不同的报告首页上，{_UNNUMBERED}")
    assert src.count("印在不同的报告首页上") == len(files) and src.count("待核实") == 1


@pytest.mark.parametrize("files, expected", [
    ([_file(_normal(1), name="甲.pdf"), _file(_normal(1), name="乙.pdf")], 1),  # 重复上传
    ([_file(*(_normal(n) for n in (1, 2, 3))), _file(_normal(1), name="1.pdf"), _file(_normal(2), name="2.pdf")], 3),
    # Word 与 PDF 只是文字顺序不同
    ([_file(_normal(1)), _file("\n".join(reversed(_normal(1).split("\n"))), name="报告.docx")], 1),
    # 封面、首页、续页同一个编号
    ([_file(*(t for n in (1, 2) for t in (f"封面\n报告编号：{_no(n)}", _normal(n), f"续页\n报告编号：{_no(n)}")))], 2),
    # 续页的标签后面接着型号
    ([_file(_normal(1), "续页\n报告编号：\n1000XX-EN")], 1),
])
def test_ordinary_materials_are_not_flagged(files, expected):
    # 防误报：修复前也通过
    qty, src = count_acceptance_units(files)
    assert qty == expected and "待核实" not in src


def test_found_number_on_reordered_copies_counts_once():
    # 编号离开标签时，Word 与 PDF 文字顺序不同也算同一张首页，编号照取
    no, *rest = _no_before_label(1).split("\n")
    assert _qty(_file("\n".join([no, *rest])), _file("\n".join([*rest[:3], no, *rest[3:]]), name="报告.docx")) == 1


def _unlike(no: str) -> str:
    return f"电梯验收检验报告\n报告编号：{no}\n检验结论：合格"


@pytest.mark.parametrize("files, flagged", [
    ([_file(_normal(1)), _file(_unlike("DT-0123"), name="乙.pdf")], ["《乙.pdf》没认出设备代码和报告编号"]),
    (
        [_file(_normal(1)), *(_file(_unlike(f"TJ-2309-001{i}"), name=f"{i}.pdf") for i in (2, 3))],
        ["《2.pdf》没认出设备代码和报告编号", "《3.pdf》没认出设备代码和报告编号"],
    ),
    ([_file(*map(_unlike, ("DT-23-0998", "DT-23-0999", "DT-23-10000")))], ["《报告.pdf》有 2 页的报告编号没认出"]),
    ([_file(*map(_unlike, ("DT-23-9999", "DT-23-10000")))], ["《报告.pdf》有 1 页的报告编号没认出"]),
    ([_file(_normal(1)), _file(f"{_no(2)}\n检验结论\n报告编号：", name="乙.pdf")], ["《乙.pdf》没认出设备代码和报告编号"]),
])
def test_unrecognized_number_without_head_is_flagged(files, flagged):
    # 编号不像编号、文件里又没有「设备品种」「设备代码」栏：不算台数，但要提醒
    qty, src = count_acceptance_units(files)
    assert qty == 1 and src.endswith(f"；{'；'.join(flagged)}，{_UNNUMBERED}")


def test_more_numbers_than_codes_is_told_first():
    # 没有首页栏，既有报告编号多于设备代码，又有不像编号的：写数量对比，不被后一条盖住（修复前也通过）
    pages = [f"设备代码：{_code(1)}\n报告编号：{_no(1)}", f"报告编号：{_no(2)}", _unlike("DT-0123")]
    _, src = count_acceptance_units([_file(*pages)])
    assert "；《报告.pdf》报告编号 2 个、设备代码 1 个，有报告没认出设备代码，" in src


def test_code_and_number_of_different_reports_are_not_paired():
    # 甲页只有设备代码、乙页只有编号，两页都是首页：是两份报告，不配成一对
    read = read_text_reports([_file(f"设备品种\n设备代码：{_code(1)}", _normal(2))])
    assert [tuple(i) for i in read.ids] == [(_code(1), None)] and read.gaps


def test_other_code_style_beside_a_long_number_is_kept():
    # 一页两份报告，一个设备代码是 20 位、一个是别的写法，都紧跟标签：两个都算（防误改：修复前也通过）
    assert _qty(_file(f"设备品种\n设备代码：{_code(1)}\n设备品种\n设备代码：3110990000A")) == 2


_CODE_17 = "31109999209900001"  # 早年的 17 位设备代码


@pytest.mark.parametrize("other", [_OTHER_20, _code(7777)])  # 受理号、防伪码、注册代码，也可能以 3110 开头
@pytest.mark.parametrize("pages, expected, flagged", [
    # 同一页有两处「设备品种」（封面和首页存在一个 Word 里），另印一个 20 位数字
    (lambda x: [f"{_normal(1)}\n设备代码：{_code(1)}\n设备品种\n防伪码 {x}"], 1, True),
    (lambda x: [f"{_normal(n)}\n设备代码：{_code(n)}\n设备品种\n防伪码 {int(x) + n}" for n in (1, 2)], 2, True),
    # 封面也有这两栏但没有值，印着受理号
    (lambda x: [
        f"报告编号：{_no(1)}\n受理号 {x}\n设备品种\n设备代码\n施工类别", f"{_normal(1)}\n设备代码：{_code(1)}",
    ], 1, True),
    # 没有「设备品种」栏，续页有「设备代码」栏和防伪码
    (lambda x: [
        f"报告编号：{_no(1)}\n设备代码\n施工类别\n{_code(1)}", f"设备代码\n检验结论\n防伪码 {x}\n报告编号：{_no(1)}",
    ], 1, False),
    # 「设备代码」后面是 17 位，页上另有 20 位注册代码
    (lambda x: [
        f"{_normal(1)}\n设备代码：{_CODE_17}\n注册代码 {x}", f"报告编号：{_no(1)}\n设备代码：{_CODE_17}\n检验结论",
    ], 1, False),
])
def test_other_long_number_does_not_add_a_unit(pages, expected, flagged, other):
    # 以前页上另外的 20 位数字也数成一台，而且没有提醒
    qty, src = count_acceptance_units([_file(*pages(other))])
    assert qty == expected and ("可能不全，待核实" in src) == flagged


def test_number_in_another_style_away_from_its_label_is_not_a_report_number():
    # 封面也有「设备品种」「报告编号」两栏但没有值，印着合同号，首页编号正常：合同号的写法与报告编号不同，不当成另一份
    cover = "监督检验报告\n合同 HT2099-0012\n设备品种\n报告编号：\n曳引"
    qty, src = count_acceptance_units([_file(cover, _normal(1))])
    assert qty == 1 and src.endswith(f"；《报告.pdf》报告首页 2 份、报告编号 1 个，{_UNNUMBERED}")


def test_contract_number_shaped_like_a_report_number_on_the_cover():
    # 合同号只有字母和报告编号不同：同一文件里有紧跟标签的编号可比，字母不同的不当成另一份
    cover = "监督检验报告\n合同 HT2099000012\n设备品种\n报告编号：\n曳引"
    qty, src = count_acceptance_units([_file(cover, _normal(1))])
    assert qty == 1 and src.endswith(f"；《报告.pdf》报告首页 2 份、报告编号 1 个，{_UNNUMBERED}")
    # 字母与其中一个紧跟标签的编号相同，照取
    escalator = "监督检验报告\n报告编号：FT2099000001\n设备品种：扶梯"
    qty, src = count_acceptance_units([_file(_normal(1), escalator, _no_before_label(2))])
    assert qty == 3 and "待核实" not in src


def test_reports_with_different_letters_all_away_from_labels_are_counted():
    # 曳引梯、扶梯合在一份文件里，编号字母不同、都离开标签：没有紧跟标签的可比，都算（防误改：修复前也通过）
    pages = [_no_before_label(n).replace("TJ", kind) for kind in ("TJ", "FT") for n in (1, 2)]
    qty, src = count_acceptance_units([_file(*pages)])
    assert qty == 4 and "待核实" not in src


_COVER = "监督检验报告\n合同 HT2099-0012\n设备品种\n报告编号：\n曳引"


def test_cover_file_with_a_contract_number_is_flagged_as_extra():
    # 封面单独一个文件，合同号离开标签、写法与另一份文件里的报告编号不同：台数照旧，提醒可能多算
    files = [_file(_COVER, name="封面.pdf"), _file(_normal(1))]
    note = "《封面.pdf》报告编号 HT2099-0012 与其他报告写法不同，可能不是报告编号，台数可能偏多，待核实"
    qty, src = count_acceptance_units(files)
    assert qty == 2 and src.endswith(f"；{note}")
    # 审核页取的签约台数、起诉状里的台数都提醒律师
    fields: dict = {}
    apply_acceptance_count(fields, files)
    apply_derived_fields(fields, files)
    assert "台数可能偏多，待核实" in fields["elevator_qty"]["src"]
    assert "⚠️ 待核实：2" in render_complaint(fields)
    # 另有报告没认出编号：两条并成一句，只写一个「待核实」
    _, src = count_acceptance_units([*files, _file("设备品种：曳引\n报告编号：", name="乙.pdf")])
    assert src.endswith(f"可能不是报告编号；《乙.pdf》没认出设备代码和报告编号，{_UNNUMBERED}")


@pytest.mark.parametrize("files", [
    # 几家检测机构的编号写法不同，都紧跟标签
    [_file(f"监督检验报告\n报告编号：{no}\n设备品种：曳引", name=f"{no}.pdf")
     for no in ("TJ2099000001", "XG-FTJ-2099-9001", "WJ-TJ(3110)-2099-01211")],
    # 编号都离开标签，或写法与其他文件紧跟标签的相同
    [_file(_no_before_label(1), name="甲.pdf"), _file(_no_before_label(2), name="乙.pdf"), _file(_normal(3))],
    # 离开标签的那份另有紧跟标签的编号
    [_file(_normal(1), _no_before_label(2), name="甲.pdf"),
     _file("报告编号：XG-FTJ-2099-9001\n设备品种：扶梯", name="乙.pdf")],
])
def test_ordinary_number_styles_are_not_flagged(files):
    # 防误报：修复前也通过
    qty, src = count_acceptance_units(files)
    assert qty == 3 and "待核实" not in src


def test_two_number_styles_after_their_labels_are_both_counted():
    # 同一文件里两份报告的编号写法不同、都紧跟标签：都算，不提醒（防误改：修复前也通过）
    qty, src = count_acceptance_units([_file(_normal(1), "报告编号：XG-FTJ-2024-9001\n设备品种：扶梯")])
    assert qty == 2 and "待核实" not in src


def _code_apart(n: int, code: int) -> str:
    return f"报告编号：{_no(n)}\n设备品种\n设备代码\n施工类别\n{_code(code)}\n曳引"


def test_different_numbers_with_the_same_code_are_flagged():
    # 3 台 4 份报告，有一台检验了两次、设备代码离开标签：台数按编号写，提醒可能是同一台
    pages = [_code_apart(1, 1), _code_apart(2, 2), _code_apart(3, 3), _code_apart(4, 1)]
    same = f"报告编号 {_no(1)}、{_no(4)} 印着同一个设备代码，可能是同一台电梯"
    qty, src = count_acceptance_units([_file(*pages)])
    assert qty == 4 and src.endswith(f"；《报告.pdf》{same}，{_NO_CODE}")
    # 分在两个文件里
    qty, src = count_acceptance_units([_file(pages[0]), _file(pages[3], name="乙.pdf")])
    assert qty == 2 and src.endswith(f"；《报告.pdf》{same}；《乙.pdf》{same}，{_NO_CODE}")


@pytest.mark.parametrize("files, expected", [
    ([_file(_code_apart(1, 1), name="甲.pdf"), _file(_code_apart(1, 1), name="乙.pdf")], 1),  # 重复上传
    ([_file("\n".join(_code_apart(n, n) for n in (1, 2, 3)), name="报告.docx")], 3),  # 一个 Word 放三份
    # 设备代码不同、报告编号相同：算两台（#607）
    ([_file(*(f"{_normal(1)}\n设备代码：{_code(n)}" for n in (1, 2)))], 2),
])
def test_reports_with_their_own_codes_are_not_flagged(files, expected):
    # 防误报：修复前也通过
    qty, src = count_acceptance_units(files)
    assert qty == expected and "待核实" not in src


def test_comparison_signs_in_typed_text_are_kept():
    # 文字版里的「<」「>」是大小比较，不是 HTML 标签：中间的报告不能丢（防误改：修复前也通过）
    text = "\n".join([_normal(1), "平层偏差 <10mm", _normal(2), "绝缘电阻 >0.5MΩ", _normal(3)])
    assert _qty(_file(text, name="报告.docx")) == 3


def test_labels_between_comparison_signs_are_still_seen():
    # 乙没认出任何标识，两栏的名字正好夹在「<」「>」之间：仍认得出是报告，提醒律师
    known = _file(f"{_normal(1)}\n设备代码：{_code(1)}")
    qty, src = count_acceptance_units([known, _file("载重<1000\n设备品种：曳引\n设备代码：\n速度>1", name="乙.pdf")])
    assert qty == 1 and src.endswith(f"；《乙.pdf》没认出设备代码和报告编号，{_UNNUMBERED}")


@pytest.mark.parametrize("label", [
    "设备<br>品种", "设**备品**种", "**设备代码**", "<td>设备<br/>品种</td>",
])
def test_scanned_labels_broken_by_markup_are_still_seen(label):
    # 扫描件的栏目名中间夹着换行标签、粗体符号：仍认得出是报告（防误改：修复前也通过）
    scan = {**_file(f"监督检验报告\n{label}\n检验结论：合格"), "is_scanned": True}
    assert [g.detail for g in read_text_reports([scan]).gaps] == ["没认出设备代码和报告编号"]


def test_id_printed_twice_on_a_page_is_still_paired():
    # 代码、编号各印了两遍（页眉和正文，或多页报告存成 Word）：去重后各一个，照样配对
    text = f"{_normal(1)}\n设备代码：{_code(1)}"
    assert [tuple(i) for i in read_text_reports([_file(f"{text}\n{text}")]).ids] == [(_code(1), _no(1))]
