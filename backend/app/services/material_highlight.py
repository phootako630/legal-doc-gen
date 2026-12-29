# 审核工作区的高亮框（#252，规格 #251「材料定位（后端）」）：律师点一个出处在文字页上的字段，材料面板在命中位置画框。
#
# 框只表达一件事：这一页原文里，这个位置写着与字段值逐字相同的文字（#252 维护者决定）。画不画框只看这一页的
# 文字层，不看值是怎么读出来的（OCR / 文字层），也不看出现几次；没框时给律师的原因提示见 #256。
#   画框   —— 出处页是文字页（text_layer.page_kind 归为 text，与上传解析同一口径）、锚定按字面命中
#             （字段出处 anchor_literal 为 True）、值在文字层里搜得到坐标。
#             这一页上逐字命中多处时每一处都框出（按命中在文字里的先后排，前端滚到第一个框）；
#             相互重叠的命中（「ABAB」在「ABABABA」里）是同一串字，只算最前面那一处；
#             数字值在更长的数字串里的「命中」（账号里的「90000」）不算，与锚定同一数字边界（见下）。
#             文字页上的 OCR 字段（如整份文字很少、按扫描件处理的 PDF 里的文字页，值读自按需 OCR）照样画框：
#             框只说明原文这里写着这个值，出处里的「OCR识别，请核实」附注照常显示，律师照常核实。
#   只跳页 —— 扫描页（没有文字层、扫描文字层、乱码文字层；扫描页上带「OCR识别，请核实」附注的字段也一样：
#             扫描文字层是扫描仪认的字，不是原文，哪怕搜得到也不拿它定坐标，扫描页画框见 #249）；
#             原文未找到的待核实字段（#254：定位页是模型写的页，这一页没有找到这个值，不搜坐标，见 _HIT_REASONS）；
#             等价命中的字段（金额、日期、台数、条款号按等价规则命中）：命中片段只是值本身，原文不这样写，按字面
#             在页里搜会框到别处（金额 90000 按等价命中时，字面搜会落在账号「6222 0219 0000 1234」里；「3台」
#             框到「13台」；条款号框到转引它的那一行），所以不搜坐标；升级前的字段没有 anchor_literal，同样只跳页；
#             例外：金额、日期的等价命中处与值只差空白（「2026 年 8 月 15 日」）时锚定记为字面命中，照常画框（#280）；
#             数字边界（#278，已修复）：值首尾是数字时，锚定按字面命中与这里搜坐标都要求前后不紧连数字
#             （anchoring.digit_bounded），金额 90000 不会命中在账号 6222021900001234 里；同一页既有正确金额、
#             又有包含它的账号时，只框金额那一处；小数部分也算（#289）：「90000」不框在「90000.50」里；
#             文字页上搜不中坐标的字段。
#   没画框的原因与命中处数随材料定位返回（#256，只给分类和计数，不含取值，见 box_note）：材料面板据此说明「本页有
#   N 处相同文字」「原文写法与左侧内容不同」「未能标出位置」「扫描页暂不标出位置」，律师不会觉得有的有框、有的没框。
#   多份材料同等命中的字段（#256）各份候选材料按同一规则逐份搜框，见 add_same_hit_boxes。
#   Word 材料（#247）没有坐标、不搜框，按同一事件记一条日志（material 为 word，结果与计数见 word_material.word_log）。
#   文字页上的每个字段记一条 material_highlight 运行日志（只记字段 key、页码、结果、画上框的命中处数 hits，
#   不记取值、文件名），结果见 TextPageResult，用来统计退回比例。读文字层出错时这份材料不给框、照常给页码，记 material_highlight_failed。
#
# 坐标怎么搜：只读文字层（get_text 的逐字坐标），不渲染页面。按锚定命中的片段（字段出处 anchor，即
# Provenance.matched_text）在这一页的文字层里找，比对口径用锚定自己的 anchoring.literal_hits（NFKC 归一、去掉全部
# 空白）：中文换行处文字层里没有空格，锚定照样算命中，PyMuPDF 的 search_for 却要原文在断行处有空格才搜得到，
# 而且它另有一套大小写、空白处理，会与锚定结果对不上，所以不用它。
# 字面命中却搜不中、或不画框的常见原因：锚定比的文字与文字层写法不同（如整份文字很少、按扫描件处理的 PDF，
# 其中的文字页也按需 OCR 了，锚定比的是 OCR 文字，OCR 认错一个字文字层里就搜不到）；逐字归一与整段归一结果
# 不同（组合字符等），整页对不准坐标，一个框都不画。
#
# 不用 PDF.js 在浏览器里搜文字（这条不是「可以简化」的地方）：PDF.js 与 PyMuPDF 提取文字的方式不同（字序、空白、
# 连字、私有区字符），浏览器搜到的位置会和后端锚定的结果对不上——律师看到的框必须是锚定核实过的那处原文。
#
# 坐标：PDF 用户空间，单位 pt（1/72 英寸），原点在页面左下角、y 向上，不随页面旋转（/Rotate）变，与 PDF 里
# /Rect 的写法相同；前端交给 PDF.js 的 viewport.convertToViewportPoint 逐角换成屏幕坐标，缩放、旋转都由它处理。
# 值跨行时每行一个框；多处命中时每处各自的框依次排列。
from __future__ import annotations

import asyncio
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any, Literal

import fitz  # PyMuPDF

from app.services import file_store, run_log
from app.services.anchoring import digit_bounded, literal_hits
from app.services.material_location import find_material
from app.services.text_layer import PageKind, page_kind
from app.services.word_material import word_log

# 打开暂存的 PDF、读文字层是同步的本地 CPU 活：放专用线程池，不占默认池（登录校验等短请求用）。
# 只给 1 个线程：画框不急，不和上传解析、按需 OCR 的渲染抢 CPU
_HIGHLIGHT_POOL = ThreadPoolExecutor(
    max_workers=1, thread_name_prefix="material-highlight"
)

# 文字页上的结果：boxed 命中一处、画上框；multiple 命中多处、全部框出；not_found 搜不中；equivalent 等价命中、
# 不搜；legacy 升级前的字段没有 anchor_literal、不搜。后三种退回只给页码，退回比例只算这三种
TextPageResult = Literal["boxed", "not_found", "multiple", "equivalent", "legacy"]

# 值在定位页上命中的定位依据：只有它们搜坐标。原文未找到（not_found）的定位页是模型写的页，这一页没有找到这个值，
# 不搜、不画框，也不记画框日志（#254）；缺失（missing）、原文未找到又没有可跳页（not_found_unviewable）没有页
_HIT_REASONS = ("normal", "ocr_uncertain")


@dataclass(frozen=True)
class BoxSearch:
    """一个字段在一页上的搜索结果。text_page 为 False 时是扫描页，不搜、不记日志。"""

    text_page: bool
    result: TextPageResult | None = None
    boxes: tuple[dict[str, float], ...] = ()
    hits: int = 0  # 画上框的命中处数（没画框为 0）


# 值在材料页上命中却没画框的原因（#256）：equivalent 原文写法与左侧内容不同（等价命中）、no_coords 文字页上没找到
# 坐标、scanned 扫描页。材料定位（agent/state.MaterialLocation.no_box）用同一个类型
NoBoxReason = Literal["equivalent", "no_coords", "scanned"]

# 文字页上没画框的结果 → 材料定位里的无框原因（#256）。升级前的字段（legacy）说不清是不是等价命中，与搜不中一样
# 说「未能标出位置」
_NO_BOX: dict[TextPageResult, NoBoxReason] = {
    "equivalent": "equivalent",
    "not_found": "no_coords",
    "legacy": "no_coords",
}


def box_note(hit: BoxSearch | None) -> dict[str, Any]:
    """
    一处定位的框与画框说明（#256）：{boxes, hits, no_box}。hits 画上框的命中处数；no_box 没画框的原因
    （扫描页 scanned、等价命中 equivalent、文字页上没找到坐标 no_coords）。没搜（读文字层出错、暂存材料已清除）时
    no_box 为 None：前者照常只跳页，后者材料面板本身就打不开。
    """
    if hit is None:
        return {"boxes": [], "hits": 0, "no_box": None}
    if not hit.text_page:
        return {"boxes": [], "hits": 0, "no_box": "scanned"}
    no_box = _NO_BOX.get(hit.result) if hit.result else None
    return {"boxes": list(hit.boxes), "hits": hit.hits, "no_box": no_box}


# 框的上下边按基线算：字号的多少倍在基线以上、以下。汉字约占 0.88 / 0.12，「g」「p」往下伸到约 0.24
_ABOVE_BASELINE = 0.9
_BELOW_BASELINE = 0.25


def _char_rect(ch: dict, size: float, line: dict) -> fitz.Rect:
    """
    一个字的框：沿行方向的两边照 PyMuPDF 给的，垂直于行的两边按基线和字号算。PyMuPDF 的上下边取自 PDF 字体信息里的
    Ascent / Descent，有的 PDF 把 Descent 写成正数（微软雅黑应为 -262，写成 262），框就整体偏高、露出下半截字；
    基线位置不受影响。竖排、斜排的字照用 PyMuPDF 的框。
    """
    rect = fitz.Rect(ch["bbox"])
    (x, y), (dx, dy) = ch["origin"], line["dir"]
    above, below = size * _ABOVE_BASELINE, size * _BELOW_BASELINE
    if line["wmode"] or min(abs(dx), abs(dy)) > 0.01:
        return rect
    if abs(dx) > abs(dy):  # 横着写；dx 为负是倒过来的
        rect.y0, rect.y1 = (y - above, y + below) if dx > 0 else (y - below, y + above)
    else:  # 整行转了 90 度：dy 为负时从下往上写，字的上方朝左
        rect.x0, rect.x1 = (x - above, x + below) if dy < 0 else (x - below, x + above)
    return rect


def _line_chars(page: Any) -> list[tuple[str, fitz.Rect, int]]:
    """
    文字层逐字（字，坐标，所在行号）。flags 与 get_text() 默认相同，字序、字形与解析时的逐页文字一致；
    坐标是 PyMuPDF 的页面坐标（未旋转、裁剪框左上角为原点、y 向下）。
    """
    chars: list[tuple[str, fitz.Rect, int]] = []
    line_no = 0
    raw = page.get_text("rawdict", flags=fitz.TEXTFLAGS_TEXT)
    for block in raw.get("blocks", []):
        for line in block.get("lines", []):
            for span in line.get("spans", []):
                for ch in span.get("chars", []):
                    chars.append((ch["c"], _char_rect(ch, span["size"], line), line_no))
            # 行与行之间补一个换行：和 get_text() 一样，跨行的片段按去掉空白后比对
            chars.append(("\n", fitz.Rect(), line_no))
            line_no += 1
    return chars


def _to_pdf_space(page: Any, rect: fitz.Rect) -> dict[str, float]:
    """
    页面坐标换成 PDF 用户空间（左下角原点、y 向上，单位 pt）。PyMuPDF 的 cropbox 横坐标照 PDF 写、纵坐标从
    mediabox 顶边往下量，所以裁剪框在 PDF 里的左边是 cropbox.x0、顶边是 mediabox.y1 - cropbox.y0。
    不用 page.transformation_matrix：它在页面既有裁剪框又有旋转时会丢掉裁剪框的偏移。
    """
    left = page.cropbox.x0
    top = page.mediabox.y1 - page.cropbox.y0
    return {
        "x0": round(left + rect.x0, 2),
        "y0": round(top - rect.y1, 2),
        "x1": round(left + rect.x1, 2),
        "y1": round(top - rect.y0, 2),
    }


def _search_page(
    page: Any, anchor: str
) -> tuple[TextPageResult, tuple[dict[str, float], ...], int]:
    """
    在一页文字层里找锚定片段：每一处命中按行合并成框（跨行时每行一个），各处按命中在文字里的先后排列。
    返回（结果，框，画上框的命中处数）。
    """
    chars = _line_chars(page)
    stripped, hits = literal_hits(anchor, "".join(c for c, _, _ in chars))
    if not hits:
        return "not_found", (), 0
    # 处理后原文的第 i 个字来自文字层的哪个字：逐字做与 literal_hits 相同的 NFKC 归一、去空白
    owner = [
        i
        for i, (c, _, _) in enumerate(chars)
        for n in unicodedata.normalize("NFKC", c)
        if not n.isspace()
    ]
    if len(owner) != len(stripped):
        # 逐字归一与整段归一结果不同（组合字符等），对不准坐标，整页不画框
        return "not_found", (), 0
    # 片段本身按同一口径处理后的长度（片段当原文传进去，处理后的原文就是它自己）
    length = len(literal_hits(anchor, anchor)[0])
    # 与锚定同一数字边界（#278）：数字值在更长的数字串里（账号里的「90000」）不算命中，不框。
    # 看命中首尾在文字层里紧挨着的那个字（保留空白与行间换行）：与锚定第 1 步一样，换行、空格把数字隔开；
    # 若按去空白后的文本看，行尾的「90000」会和下一行行首的「2」连成一串，锚定命中了这里却框不上
    layer = "".join(c for c, _, _ in chars)
    hits = [
        h for h in hits if digit_bounded(layer, owner[h], owner[h + length - 1] + 1)
    ]
    if not hits:
        return "not_found", (), 0
    boxes: list[dict[str, float]] = []
    boxed_hits = 0
    # literal_hits 会把重叠的命中都报出来（如「ABAB」在「ABABABA」里命中两次），这些都是同一串字，
    # 只取最前面那一处，跳过与上一处重叠的；不重叠的命中照样各算一处
    next_free = 0
    for start in hits:
        if start < next_free:
            continue
        next_free = start + length
        lines: dict[int, fitz.Rect] = {}
        for i in sorted({owner[k] for k in range(start, start + length)}):
            _, rect, line_no = chars[i]
            lines[line_no] = (
                lines[line_no] | rect if line_no in lines else fitz.Rect(rect)
            )
        found = [_to_pdf_space(page, r) for r in lines.values() if not r.is_empty]
        if found:
            boxes.extend(found)
            boxed_hits += 1
    if not boxed_hits:
        return "not_found", (), 0
    return ("boxed" if boxed_hits == 1 else "multiple"), tuple(boxes), boxed_hits


def search_boxes(
    pdf_path: str, wanted: dict[str, tuple[int, str | None, bool | None]]
) -> dict[str, BoxSearch]:
    """
    一份暂存 PDF 上各字段的搜索结果：wanted 是 字段 key → (页码, 锚定片段, 是否字面命中)；是否字面命中为 None 指
    升级前的字段没有记。只有字面命中的才搜坐标。同步，在 _HIGHLIGHT_POOL 里跑。
    同一页只归类一次；页码越界的字段不出现在结果里。暂存文件恰好被过期清理删掉、或打不开时一个框都不给
    （只跳页；材料面板自己会提示材料打不开），不让案件结果因画框出错。
    """
    out: dict[str, BoxSearch] = {}
    try:
        doc = fitz.open(pdf_path)
    except (fitz.FileNotFoundError, fitz.FileDataError):
        return out
    with doc:
        kinds: dict[int, PageKind] = {}
        for key, (page_no, anchor, literal) in wanted.items():
            if not 1 <= page_no <= doc.page_count:
                continue
            page = doc[page_no - 1]
            if page_no not in kinds:
                kinds[page_no] = page_kind(page)
            if kinds[page_no] != "text":
                out[key] = BoxSearch(text_page=False)
                continue
            if literal is None:
                out[key] = BoxSearch(text_page=True, result="legacy")
            elif not literal:
                out[key] = BoxSearch(text_page=True, result="equivalent")
            else:
                result, boxes, hits = (
                    _search_page(page, anchor) if anchor else ("not_found", (), 0)
                )
                out[key] = BoxSearch(
                    text_page=True, result=result, boxes=boxes, hits=hits
                )
    return out


def _box_targets(locations: dict[str, dict]) -> list[tuple[str, dict]]:
    """要补框的定位：（字段 key，定位）。冲突字段按来源逐个补（#255），框按来源字段自己的锚定片段搜。"""
    targets: list[tuple[str, dict]] = []
    for key, loc in locations.items():
        if loc["reason"] == "conflict":
            targets.extend((src["field"], src) for src in loc["sources"])
        else:
            targets.append((key, loc))
    return targets


async def add_boxes(
    run_id: str, locations: dict[str, dict], fields: dict, files: list[dict]
) -> dict[str, dict]:
    """
    给材料定位（material_location.locate_fields 的结果）补上高亮框 boxes：画得上框的给框列表，其余为空列表、只给页码；
    原文未找到的定位不搜坐标，boxes 为空列表；没有页的定位（缺失、原文未找到又没有可跳页）原样返回。
    冲突字段的各来源（#255）按同一规则逐个补框，来源字段同时也是别的字段的定位时只搜一次、只记一条日志。
    文字页上的每个字段记一条 material_highlight 运行日志（字段 key、页码、结果、画上框的命中处数 hits）。
    画框是辅助：读某份材料的文字层出了任何错，这份材料都不给框、照常给页码，不能让取案件、分析、续审跟着失败。
    """
    by_file: dict[str, dict[str, tuple[int, str | None, bool | None]]] = {}
    for key, loc in _box_targets(locations):
        if loc.get("reason") not in _HIT_REASONS:
            continue
        file_id = find_material(run_id, loc["material"], files)
        node = fields.get(key) if isinstance(fields.get(key), dict) else {}
        anchor = node.get("anchor")
        literal = node.get("anchor_literal")
        if file_id:
            by_file.setdefault(file_id, {})[key] = (
                loc["page"],
                anchor if isinstance(anchor, str) else None,
                literal if isinstance(literal, bool) else None,
            )
    found = await _search_files(run_id, by_file)
    logged: set[str] = set()

    def boxed(key: str, loc: dict) -> dict:
        if loc.get("page") is None:
            return loc  # 缺失、原文未找到又没有可跳页的字段、定不到页的冲突来源没有页，不给框
        word = loc.get("word")
        if word is not None:
            # Word（#247）没有坐标：标出位置随定位给出，这里只记一条同口径的日志（PR #315 维护者决定第 3 点）
            if loc.get("reason") in _HIT_REASONS and key not in logged:
                logged.add(key)
                run_log.log_event(
                    "material_highlight", run_id=run_id, field=key, **word_log(word)
                )
            return {**loc, "boxes": [], "hits": 0, "no_box": None}
        hit = found.get(key)
        if hit is not None and hit.text_page and key not in logged:
            logged.add(key)
            run_log.log_event(
                "material_highlight",
                run_id=run_id,
                field=key,
                page=loc["page"],
                result=hit.result,
                hits=hit.hits,
            )
        # 原文未找到的定位不搜，hit 为 None：没有框、也不说无框原因（#256）
        return {**loc, **box_note(hit)}

    out: dict[str, dict] = {}
    for key, loc in locations.items():
        if loc["reason"] == "conflict":
            out[key] = {**loc, "sources": [boxed(s["field"], s) for s in loc["sources"]]}
        else:
            out[key] = boxed(key, loc)
    return out


async def _search_files(
    run_id: str, by_file: dict[str, dict[str, tuple[int, str | None, bool | None]]]
) -> dict[str, BoxSearch]:
    """按暂存材料逐份在 _HIGHLIGHT_POOL 里搜框：by_file 是 暂存编号 → search_boxes 的 wanted。"""
    loop = asyncio.get_running_loop()
    found: dict[str, BoxSearch] = {}
    for file_id, wanted in by_file.items():
        path = file_store.path(file_id)
        if path is None:
            continue  # 暂存的材料已清除：材料面板本身也打不开，这里不必再记
        try:
            found.update(
                await loop.run_in_executor(_HIGHLIGHT_POOL, search_boxes, path, wanted)
            )
        except Exception as exc:  # noqa: BLE001 — 画框是尽力而为，不能挡住案件结果
            # 只记字段 key 与异常类型名：异常原文可能带文件路径或原文片段
            run_log.log_event(
                "material_highlight_failed",
                run_id=run_id,
                fields=sorted({k.split(_CANDIDATE_SEP)[0] for k in wanted}),
                error=type(exc).__name__,
            )
    return found


# 同等命中候选材料在搜索里的键：字段 key + 分隔符 + 第几份（字段 key 里没有这个字符）
_CANDIDATE_SEP = "#"


async def add_same_hit_boxes(
    run_id: str, locations: dict[str, dict], files: list[dict]
) -> dict[str, dict]:
    """
    给多份材料同等命中的字段（material_location.locate_noted_fields 的 same_hit）的各份候选材料补框与画框说明
    （#256），规则同 add_boxes：按每份自己的命中片段搜，文字页上逐字搜得到坐标的给框。候选里内部用的命中片段
    anchor / anchor_literal 在这里去掉，不进响应。文字页上的每份候选记一条 material_highlight 运行日志
    （字段 key、第几份 candidate、页码、结果、命中处数）。其余定位原样返回。
    """
    by_file: dict[str, dict[str, tuple[int, str | None, bool | None]]] = {}
    for key, loc in locations.items():
        if loc["reason"] != "same_hit":
            continue
        for i, cand in enumerate(loc["candidates"]):
            file_id = find_material(run_id, cand.get("material") or "", files)
            if file_id and "page" in cand:
                anchor, literal = cand.get("anchor"), cand.get("anchor_literal")
                by_file.setdefault(file_id, {})[f"{key}{_CANDIDATE_SEP}{i}"] = (
                    cand["page"],
                    anchor if isinstance(anchor, str) else None,
                    literal if isinstance(literal, bool) else None,
                )
    found = await _search_files(run_id, by_file) if by_file else {}
    out: dict[str, dict] = {}
    for key, loc in locations.items():
        if loc["reason"] != "same_hit":
            out[key] = loc
            continue
        candidates: list[dict] = []
        for i, cand in enumerate(loc["candidates"]):
            shown = {k: v for k, v in cand.items() if k not in ("anchor", "anchor_literal")}
            if cand.get("word") is not None:
                # Word 候选（#247）：不搜框，按同一事件记一条（同 add_boxes 里的 Word）
                run_log.log_event(
                    "material_highlight",
                    run_id=run_id,
                    field=key,
                    candidate=i,
                    **word_log(cand["word"]),
                )
                shown.update(box_note(None))
            elif "page" in cand:
                hit = found.get(f"{key}{_CANDIDATE_SEP}{i}")
                if hit is not None and hit.text_page:
                    run_log.log_event(
                        "material_highlight",
                        run_id=run_id,
                        field=key,
                        candidate=i,
                        page=cand["page"],
                        result=hit.result,
                        hits=hit.hits,
                    )
                shown.update(box_note(hit))
            candidates.append(shown)
        out[key] = {**loc, "candidates": candidates}
    return out
