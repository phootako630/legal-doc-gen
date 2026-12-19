# 上传材料读过 / 没读过的页（page_reads.read_and_unread）：页数没记（0 或缺失）时退回按 pages 里最大的页码算。数据全部虚构
import pytest

from app.services.page_reads import read_and_unread

_PAGES = [
    {"page": 1, "text": "第一条 工程概况：虚构项目电梯设备的供货与安装"},
    {"page": 2, "text": ""},  # 识别失败
    {"page": 4, "text": "扫描仪识别的文字", "scan_layer": True},  # 退回去用的扫描文字层，不算读过
]


@pytest.mark.parametrize("page_count", [0, None, "missing"])
def test_without_page_count_falls_back_to_largest_page_number(page_count):
    f = {"filename": "安装合同.pdf", "pages": _PAGES}
    if page_count != "missing":
        f["page_count"] = page_count
    # 最大页码 4：第 3 页不在 pages 里也算没读过
    assert read_and_unread(f) == ([1], [2, 3, 4])


def test_page_count_wins_over_pages():
    assert read_and_unread({"page_count": 6, "pages": _PAGES}) == ([1], [2, 3, 4, 5, 6])


def test_no_pages_and_no_page_count_lists_nothing():
    assert read_and_unread({"pages": []}) == ([], [])
