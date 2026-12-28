# 日期「日」的两位数字被换行 / 空格隔开（#394）：取日期的几处按同一份写法读，结果一致。全部虚构数据
import pytest

from app.services.acceptance_report import (
    first_pages_without_date,
    latest_approved_date,
)
from app.services.anchoring import anchor_value
from app.services.extraction import apply_acceptance_date, approval_sign_date
from app.services.validators import check_date_valid, parse_date

# （材料里的写法, 应读成的日期；None = 没有这一天，读不出）
_SPLIT = [
    ("2024年2月2\n6日", (2024, 2, 26)),
    ("2024年2月2 6日", (2024, 2, 26)),
    ("2024年2月3 1日", None),
    ("2024 年 2 月 2 6 日", (2024, 2, 26)),
    ("2024年2月2\r\n6日", (2024, 2, 26)),
    ("２０２４年２月２　６日", (2024, 2, 26)),  # 全角数字、全角空格
    ("2024年1月0 5日", (2024, 1, 5)),
]
# 原来就读得对、或分不清而保持现状的写法
_UNCHANGED = [
    ("2024年2月26日", (2024, 2, 26)),
    ("2024-02-26", (2024, 2, 26)),
    ("2024/2/26", (2024, 2, 26)),
    ("2024.2.26", (2024, 2, 26)),
    ("2024年2月2日", (2024, 2, 2)),
    ("2024年2月26\n日", (2024, 2, 26)),
    ("2024-02-26 10:30", (2024, 2, 26)),
    ("2024年2月2 6:30", (2024, 2, 2)),
    ("2024年2月26日 6日内付清", (2024, 2, 26)),
    ("2024-02-26 5日内付清", (2024, 2, 26)),
    ("2024年2月2\n6", (2024, 2, 2)),  # 后面没有「日」：分不清，不接
    ("2024.10.2\n5", (2024, 10, 2)),
    ("2024年2月2 63日内付清", (2024, 2, 2)),
    # 后面是「号」的是楼栋、梯号，用 - / . 分隔的日期到数字就写完了：都不接
    ("2024年2月2 6号楼", (2024, 2, 2)),
    ("2024.10.2 5号梯", (2024, 10, 2)),
    ("2024-2-2 6日内付清", (2024, 2, 2)),
    ("2024/2/2\n6日内付清", (2024, 2, 2)),
]


def _report(written: str) -> dict:
    return {"page": 1, "text": f"设备品种：曳引驱动乘客电梯\n编制：某某 日期：2024年1月8日\n批 准：某某 日期：{written}\n"}


def _approval(written: str) -> list[dict]:
    pages = [{"page": 1, "text": f"签约时间* {written}\n验收时间 -"}]
    return [{"filename": "虚构审批表.pdf", "identified_type": "审批表", "text": "", "pages": pages}]


@pytest.mark.parametrize("written, ymd", _SPLIT + _UNCHANGED)
def test_every_reader_gives_the_same_date(written, ymd):
    approved = latest_approved_date([_report(written)])
    signed = approval_sign_date(_approval(written))
    assert parse_date(written) == ymd
    assert (approved and parse_date(approved[0])) == ymd
    assert (signed and parse_date(signed[0])) == ymd
    if ymd:
        # 值与原文写法不同，只能按日期等价命中
        assert anchor_value("{:04d}-{:02d}-{:02d}".format(*ymd), f"批准日期：{written}").quality == "exact"


@pytest.mark.parametrize("written, wrong", [
    ("2024年2月2\n6日", "2024年2月2日"),
    ("2024年2月2 6日", "2024-02-02"),
    ("2024年2月3 1日", "2024年2月3日"),
    ("2024年2月3 1日", "2024-02-31"),
])
def test_first_digit_only_date_is_not_found_in_source(written, wrong):
    # 只读到第一位的错值、当月没有的日子，都不能算「原文找到了」
    assert anchor_value(wrong, f"批准日期：{written}").hit is False


def test_split_date_as_value_matches_the_full_date_only():
    # 断开的是抽取值本身：按 26 日去比，不按 2 日
    assert anchor_value("2024年2月2 6日", "批准日期：2024-02-26").quality == "exact"
    assert anchor_value("2024年2月2 6日", "批准日期：2024-02-02").hit is False


def test_latest_of_two_reports_reads_split_day():
    files = [
        {"filename": name, "identified_type": "验收报告", "text": page["text"], "pages": [page]}
        for name, page in (("虚构报告1.pdf", _report("2024年2月2\n6日")), ("虚构报告2.pdf", _report("2024年2月20日")))
    ]
    assert latest_approved_date([f["pages"][0] for f in files]) == ("2024年2月26日", 1)
    fields: dict = {}
    apply_acceptance_date(fields, files)
    assert fields["acceptance_latest_date"]["value"] == "2024年2月26日"
    assert "虚构报告1.pdf" in fields["acceptance_latest_date"]["src"]


def test_impossible_split_day_counts_as_unread():
    # 接上后当月没有这一天：校验报日期不合法；报告首页算没读到批准日期，出处才会提醒「可能不是最晚」
    assert check_date_valid("2024年2月3 1日").passed is False
    assert first_pages_without_date([_report("2024年2月3 1日"), _report("2024年2月20日")]) == 1
