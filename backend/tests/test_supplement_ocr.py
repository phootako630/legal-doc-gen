# 补充材料后重跑（#598）时，已识别的页怎么复用、停在哪一页、识别额度怎么算：因为找到条款、数够台数而停的，停在与一次传齐
# 相同的页；只因页数上限而停的，用这次的新额度接着往后读。经 HTTP 接口测，见 supplement_case.py。材料均为虚构。
import pytest

from app.agent import nodes as nodes_mod
from app.services import ocr_reuse, report_reads
from tests.supplement_case import (
    APPROVAL_TEXT,
    DISPUTE,
    FILLER,
    PAYMENT,
    SIGNATURE,
    World,
    analyze,
    approval,
    contract_pages,
    graph_values,
    report_text,
    result,
    supplement,
    word,
)

pytestmark = pytest.mark.usefixtures("accounts")


@pytest.fixture
def world(monkeypatch, model) -> World:
    return World(monkeypatch, model)


def _read(run_id: str, name: str) -> list[int]:
    """图里这份材料有文字的页。"""
    [f] = [f for f in graph_values(run_id)["files"] if f["filename"] == name]
    return [p["page"] for p in f["pages"]]


def _merged_reports(world: World, units: int, pages: int, name: str = "合并报告.pdf") -> dict:
    """前 units 页各是一台的报告首页，其余是检验项目。"""
    texts = {n: report_text(n) if n <= units else f"检验项目及其内容第{n}页：{FILLER}" for n in range(1, pages + 1)}
    return world.scan(name, "验收报告", texts)


def _same_as_all_at_once(world: World, first: list[dict], added: list[dict], everything: list[dict]) -> dict:
    """先传 first、再补 added，与一次传齐比；已识别的页一页不重送。返回补充后的案件。"""
    run_id = analyze(first)["run_id"]
    read = set(world.take_calls())
    done = supplement(run_id, add=added)
    assert not read & set(world.take_calls())
    assert result(done) == result(analyze(everything))
    return done


# ── 停在同一页 ───────────────────────────────────────────────────────────────


def test_stops_where_the_clauses_are_found(world):
    """第一次台数对不上，合同 12 页都识别了；补齐后仍在第一批找到条款就停，后面的页不拿出来。"""
    def files():
        return [approval(), world.contract(qty=2), world.report(1)]

    done = _same_as_all_at_once(world, files(), [world.report(2)], [*files(), world.report(2)])
    assert _read(done["run_id"], "安装合同.pdf") == [1, 2, 3, 4, 5]


def test_table_of_contents_still_decides_what_is_read_first(world):
    toc = "目录\n第一条 工程概况 …… 1\n第二条 合同价款 …… 3\n第五条 付款方式 …… 30\n第十二条 技术要求 …… 34\n第十九条 争议的解决 …… 50\n第二十条 其他 …… 51"
    pages = contract_pages(qty=2, total=60) | {
        2: toc, 3: f"第3页，{FILLER}", 4: f"第4页，{FILLER}", 30: PAYMENT + FILLER, 50: DISPUTE + FILLER, 51: SIGNATURE + FILLER,
    }

    def files():
        return [approval(), world.scan("安装合同.pdf", "合同", pages), world.report(1)]

    done = _same_as_all_at_once(world, files(), [world.report(2)], [*files(), world.report(2)])
    read = _read(done["run_id"], "安装合同.pdf")
    assert 30 in read and 50 in read and len(read) < 40  # 跳着读，没有从头读到尾


def test_stops_once_enough_units_are_counted(world):
    """合并报告首页只算 1 页，第一段读 31 页，不够就往后读到数够 40 台为止。"""
    def files():
        return [approval(), world.contract(qty=40), _merged_reports(world, 60, 60)]

    done = _same_as_all_at_once(world, files(), [word("说明.docx")], [*files(), word("说明.docx")])
    read = _read(done["run_id"], "合并报告.pdf")
    assert read[-1] == 41  # 第一段 31 页，再读两批


def test_first_stretch_does_not_grow_when_its_pages_are_reused(world):
    """上次因为别的原因往后读到过第 50 页；这次台数在第一段里就够了，停在第一段，不把后面的页也拿出来。"""
    first = [approval(), world.contract(qty=50), _merged_reports(world, 60, 60)]
    run_id = analyze(first)["run_id"]
    assert _read(run_id, "合并报告.pdf")[-1] == 51
    done = supplement(run_id, add=[world.contract("新合同.pdf", qty=20)], drop={"安装合同.pdf"})
    assert _read(run_id, "合并报告.pdf")[-1] == 31
    full = analyze([approval(), _merged_reports(world, 60, 60), world.contract("新合同.pdf", qty=20)])
    assert result(done) == result(full)


def test_head_pages_read_to_tell_contracts_apart_are_reused(world):
    first = [approval(), world.contract("安装合同.pdf", qty=1), world.report(1)]
    other = world.contract("买卖合同.pdf", qty=1, no="XX9000051")
    done = _same_as_all_at_once(
        world, first, [other],
        [approval(), world.contract("安装合同.pdf", qty=1), world.report(1), world.contract("买卖合同.pdf", qty=1, no="XX9000051")],
    )
    assert done["contract_unclear"] is None
    world.take_calls()
    # 再去掉那一份：开头几页存在 head_pages 里的也算识别过
    supplement(done["run_id"], drop={"安装合同.pdf"})
    assert {(n, p) for n, p in world.take_calls()} == {("买卖合同.pdf", 4), ("买卖合同.pdf", 5)}


def test_scanned_approval_is_reused(world):
    def files():
        return [world.scan("审批表.pdf", "审批表", {1: APPROVAL_TEXT, 2: FILLER})]

    _same_as_all_at_once(world, files(), [world.contract()], [*files(), world.contract()])


def test_failed_page_in_the_middle_of_reused_ones_is_retried_as_part_of_the_batch(world):
    """重新识别那一页仍失败：同一批里有复用的页，照样重试一次、不当成整批失败，后面的页接着读。"""
    pages = contract_pages(qty=1) | {3: f"第3页，{FILLER}", 8: PAYMENT + DISPUTE}
    world.fail = {("安装合同.pdf", 2)}
    run_id = analyze([approval(), world.scan("安装合同.pdf", "合同", pages), world.report(1)])["run_id"]
    assert world.take_calls().count(("安装合同.pdf", 2)) == 2
    done = supplement(run_id)
    assert world.take_calls() == [("安装合同.pdf", 2)] * 2
    assert "人民法院" in done["extracted_fields"]["dispute_clause_text"]["value"]


# ── 新额度 ───────────────────────────────────────────────────────────────────


def test_new_material_is_read_after_the_budget_ran_out(world, monkeypatch):
    """全案页数用完、后面的报告没读到；补充后有新的额度，漏传的也读得到。"""
    monkeypatch.setattr(nodes_mod, "AGENT_MAX_TOTAL_OCR_PAGES", 7)
    first = [approval(), world.contract(qty=4, total=5), *(world.report(k) for k in (1, 2, 3))]
    case = analyze(first)
    assert case["status"] == "pending" and len(world.take_calls()) == 7
    done = supplement(case["run_id"], add=[world.report(4)])
    assert world.take_calls() == [("3号梯报告.pdf", 1), ("4号梯报告.pdf", 1)]
    assert done["extracted_fields"]["elevator_qty"]["value"] == 4
    assert graph_values(case["run_id"])["ocr_pages_used"] == 3  # 另 1 页是签署栏


def test_contract_cut_off_by_its_limit_is_read_further(world, monkeypatch):
    monkeypatch.setattr(nodes_mod, "AGENT_MAX_OCR_PAGES", 10)
    pages = {n: t for n, t in contract_pages(qty=1, total=40).items()} | {3: FILLER, 18: PAYMENT + DISPUTE}
    run_id = analyze([approval(), world.scan("安装合同.pdf", "合同", pages), world.report(1)])["run_id"]
    assert [n for name, n in world.take_calls() if name == "安装合同.pdf"] == list(range(1, 11))
    done = supplement(run_id)
    assert [n for name, n in world.take_calls() if name == "安装合同.pdf"] == list(range(11, 21))
    assert "人民法院" in done["extracted_fields"]["dispute_clause_text"]["value"]


def test_approval_cut_off_by_its_limit_is_read_further(world, monkeypatch):
    monkeypatch.setattr(nodes_mod, "AGENT_MAX_APPROVAL_OCR_PAGES", 2)
    scan = world.scan("审批表.pdf", "审批表", {n: f"{APPROVAL_TEXT}\n第{n}页" for n in range(1, 6)})
    run_id = analyze([scan])["run_id"]
    for read in ([1, 2], [3, 4], [5], []):
        assert [n for _, n in world.take_calls()] == read
        supplement(run_id)


def test_reports_without_a_quantity_to_reach_are_read_further(world):
    """没有合同、审批表也没写台数：没有台数可比，一次只多读 30 页，停在上限；每补充一次接着往后读。"""
    run_id = analyze([approval(), _merged_reports(world, 1, 100)])["run_id"]
    assert [n for _, n in world.take_calls()] == list(range(1, 32))
    supplement(run_id)
    assert [n for _, n in world.take_calls()] == list(range(32, 62))
    supplement(run_id, add=[word("说明.docx")])
    assert [n for _, n in world.take_calls()] == list(range(62, 92))


def test_rest_of_the_contract_is_read_further(world, monkeypatch):
    """台数对不上时补读合同，上次到了合同的页数上限，这次接着读。"""
    monkeypatch.setattr(nodes_mod, "AGENT_MAX_OCR_PAGES", 8)
    run_id = analyze([approval(), world.contract(total=20), world.report(1)])["run_id"]
    assert max(n for name, n in world.take_calls() if name == "安装合同.pdf") == 8
    supplement(run_id)
    assert [n for name, n in world.take_calls() if name == "安装合同.pdf"] == list(range(9, 17))


def test_service_down_during_the_rerun_keeps_the_reused_pages(world):
    """识别服务在重跑时不可用：复用的页照样有，新的那份记为没读到；算分析成功，断点里写明原因。"""
    run_id = analyze([approval(), world.contract(qty=3, total=5), world.report(1)])["run_id"]
    world.down = True
    case = supplement(run_id, add=[world.report(2), world.report(3)])
    assert case["status"] == "pending" and "验收报告 1 台" in case["pending"]["question"]
    assert _read(run_id, "1号梯报告.pdf") == [1]
    world.down = False
    assert supplement(run_id)["extracted_fields"]["elevator_qty"]["value"] == 3


# ── 哪些页算识别过 ───────────────────────────────────────────────────────────


def test_only_pages_really_recognized_are_carried_over():
    layer = {"page": 1, "text": "上传时就有的文字层"}
    uploaded = [{"file_id": "a", "is_scanned": True, "pages": [layer]}, {"file_id": "b", "is_scanned": False}]
    files = [
        {"file_id": "a", "is_scanned": True, "head_pages": [{"page": 6, "text": "开头几页"}], "pages": [
            layer,
            {"page": 2, "text": "识别的"},
            {"page": 3, "text": "", "blank": True},
            {"page": 4, "text": "半", "partial": True},
            {"page": 5, "text": "扫描仪的字", "scan_layer": True},
        ]},
        {"file_id": "b", "is_scanned": False, "pages": [{"page": 1, "text": "文字版"}]},
        {"file_id": None, "is_scanned": True, "pages": [{"page": 1, "text": "没有暂存"}]},
    ]
    done = ocr_reuse.collect_done(files, uploaded, {"c": [{"page": 9, "text": "更早的"}]})
    assert {k: [p["page"] for p in v] for k, v in done.items()} == {"a": [2, 3, 6], "c": [9]}
    # 上传时文字层太少、识别后换掉了的那一页，算识别过
    assert ocr_reuse.collect_done(
        [{"file_id": "a", "is_scanned": True, "pages": [{"page": 1, "text": "识别出的全文"}]}], uploaded, None
    ) == {"a": [{"page": 1, "text": "识别出的全文"}]}


@pytest.mark.parametrize("reused, counted, plan", [
    # 三份各 4 页，全案剩 100 页，其余页上限 4：第一段复用的照占上限
    (set(), True, [(0, 1), (1, 1), (2, 1), (0, 2), (1, 2), (2, 2), (0, 3)]),
    ({(0, 2), (1, 2)}, True, [(0, 1), (1, 1), (2, 1), (0, 2), (1, 2), (2, 2), (0, 3)]),
    ({(0, 2), (1, 2)}, False, [(0, 1), (1, 1), (2, 1), (0, 2), (1, 2), (2, 2), (0, 3), (0, 4), (1, 3)]),
])
def test_reused_pages_count_against_the_cap_only_in_the_first_stretch(reused, counted, plan):
    unread = [[1, 2, 3, 4]] * 3
    assert report_reads.plan_pages(unread, 100, 4, reused, counted) == plan


def test_reused_pages_do_not_use_up_what_is_left():
    unread = [[1, 2]] * 3
    assert report_reads.plan_pages(unread, 2, 30, {(0, 1), (1, 1), (0, 2)}) == [(0, 1), (1, 1), (2, 1), (0, 2), (1, 2)]
