"""扫描文字层 / 乱码文字层诊断（#202）：逐份 PDF、逐页读文字层来源特征，看真实案卷里有没有会被误当成文字版材料的扫描件。

#202 之前解析只看字数（file_parser.pdf_layout）：扫描仪 OCR 后叠了扫描文字层的 PDF 字数够，就被当成文字版材料，
不标 OCR、锚定照样命中，认错的值以「正常」状态写进起诉状。现在解析按 services/text_layer 逐页判定，这些页按扫描页
重新识别。本脚本列出「只看字数会判成文字版材料、却有扫描文字层或乱码文字层页」的文件（即受 #202 影响的材料），
以及调阈值要看的逐页特征。

只读 PDF，不发任何请求、不写任何文件（--csv 除外）。输出含真实文件名（#202 用户决定）：只在私聊里发，不贴到 GitHub。

用法（在 backend/ 目录下；Docker 部署见 deploy/README.md「案件 eval」）：
    python scripts/text_layer_diagnose.py /srv/eval-cases
    python scripts/text_layer_diagnose.py /srv/eval-cases --csv /tmp/text_layer_pages.csv   # 逐页特征另存
    python scripts/text_layer_diagnose.py eval_fixtures                                       # 虚构案卷集，试跑看格式
"""

from __future__ import annotations

import argparse
import csv
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.file_parser import PdfLayout, pdf_layout
from app.services.text_layer import (
    FULL_PAGE_IMAGE_COVERAGE,
    GARBLED_SHARE,
    SCAN_LAYER_SHARE,
    PageKind,
    PageTextLayer,
    classify_page,
    page_text_layer,
)

# 输出用 GLOSSARY.md「材料形态」的术语：文件分文字版材料 / 扫描件，页分文字页 / 扫描页
_LAYOUT_NAMES: dict[str, str] = {
    "text": "文字版材料",
    "scanned": "扫描件",
    "partial": "扫描件（含文字页）",
}
_KIND_NAMES: dict[str, str] = {
    "text": "文字页",
    "scan_layer": "扫描页（带扫描文字层）",
    "garbled": "文字页（乱码文字层）",
    "no_text": "扫描页（无文字层）",
}
# 有问题的页：只看字数时会把文字层当原文用
_SUSPECT_KINDS = ("scan_layer", "garbled")
# 每份文件默认最多列这么多页的逐页特征
_DEFAULT_PAGE_ROWS = 20


@dataclass
class FileReport:
    path: str
    layout: PdfLayout | None = None
    pages: list[tuple[PageTextLayer, PageKind]] = field(default_factory=list)
    error: str | None = None

    def count(self, kind: str) -> int:
        return sum(1 for _, k in self.pages if k == kind)

    @property
    def suspect(self) -> bool:
        return any(k in _SUSPECT_KINDS for _, k in self.pages)

    @property
    def background_pages(self) -> int:
        """整页图上照常可见文字的页（电子版加背景图），判成文字页；列出来核对不是误判。"""
        return sum(
            1 for layer, k in self.pages if k == "text" and layer.full_page_image
        )


def diagnose(path: Path, root: Path) -> FileReport:
    """读一份 PDF 的逐页特征；打不开的记下原因，不中断整批。"""
    import fitz  # PyMuPDF

    rel = str(path.relative_to(root)) if path != root else path.name
    report = FileReport(rel)
    try:
        with fitz.open(path) as doc:
            layers = [page_text_layer(page) for page in doc]
            report.layout = pdf_layout([page.get_text() for page in doc])
    except Exception as exc:  # noqa: BLE001 诊断脚本：坏文件记一行继续，不让一份文件拦住整批
        report.error = f"{type(exc).__name__}: {exc}"
        return report
    report.pages = [(layer, classify_page(layer)) for layer in layers]
    return report


def _pdf_files(root: Path) -> list[Path]:
    if root.is_file():
        return [root]
    return sorted(
        p for p in root.rglob("*") if p.is_file() and p.suffix.lower() == ".pdf"
    )


def _page_row(no: int, layer: PageTextLayer, kind: PageKind) -> str:
    return (
        f"    第{no}页  字数 {layer.chars}  图片覆盖 {layer.image_coverage:.0%}  "
        f"隐形 {layer.invisible_chars}  被盖住 {layer.covered_chars}  乱码 {layer.garbled_chars}"
        f"  → {_KIND_NAMES[kind]}"
    )


def _file_line(r: FileReport) -> str:
    kinds = "、".join(
        f"{_KIND_NAMES[k]} {r.count(k)}" for k in _KIND_NAMES if r.count(k)
    )
    bg = (
        f"（其中整页背景图上的文字页 {r.background_pages}）"
        if r.background_pages
        else ""
    )
    return f"{r.path}  {len(r.pages)} 页  只看字数：{_LAYOUT_NAMES[r.layout or 'text']}  {kinds}{bg}"


def _detail(r: FileReport, max_rows: int | None) -> list[str]:
    """逐页特征：只列有整页图或有乱码字符的页（定阈值要看的），普通文字页不列。"""
    rows = [
        _page_row(i, layer, kind)
        for i, (layer, kind) in enumerate(r.pages, 1)
        if kind != "no_text" and (layer.full_page_image or layer.garbled_chars)
    ]
    if max_rows is not None and len(rows) > max_rows:
        rows = [
            *rows[:max_rows],
            f"    ……其余 {len(rows) - max_rows} 页略（--all-pages 全部列出）",
        ]
    return rows


def render(reports: list[FileReport], root: Path, max_rows: int | None) -> str:
    ok = [r for r in reports if r.error is None]
    flipped = [r for r in ok if r.layout == "text" and r.suspect]
    other = [r for r in ok if r.layout != "text" and r.suspect]
    background = [r for r in ok if not r.suspect and r.background_pages]

    out = [
        f"扫描文字层诊断（#202）：{root}，PDF 共 {len(reports)} 份",
        (
            f"判定阈值：图片覆盖 ≥ {FULL_PAGE_IMAGE_COVERAGE:.0%} 算整页图；"
            f"整页图上隐形 + 被盖住的字 ≥ {SCAN_LAYER_SHARE:.0%} 算扫描文字层；乱码字符 ≥ {GARBLED_SHARE:.0%} 算乱码文字层"
        ),
        "",
        f"== 会改判的文件：只看字数判成文字版材料，却有扫描文字层 / 乱码文字层页（{len(flipped)} 份）==",
        "   #202 之前这些页被当原文用（不标 OCR，审核页显示「正常」）；现在按扫描页重新识别",
    ]
    for r in flipped:
        out += [_file_line(r), *_detail(r, max_rows)]
    out += [
        "",
        f"== 已按扫描件处理、但有扫描文字层 / 乱码文字层页的文件（{len(other)} 份）==",
        "   #202 之前这些页直接用文字层、不重新识别；现在按扫描页重新识别",
    ]
    for r in other:
        out += [_file_line(r), *_detail(r, max_rows)]
    out += [
        "",
        f"== 只有整页背景图上的可见文字、判成文字页的文件（{len(background)} 份）==",
        "   核对这些确实是电子版（不该改判）",
    ]
    for r in background:
        out += [_file_line(r), *_detail(r, max_rows)]

    errors = [r for r in reports if r.error is not None]
    if errors:
        out += ["", f"== 打不开的文件（{len(errors)} 份）=="]
        out += [f"{r.path}  {r.error}" for r in errors]

    layouts = Counter(_LAYOUT_NAMES[r.layout or "text"] for r in ok)
    kinds = Counter(_KIND_NAMES[k] for r in ok for _, k in r.pages)
    out += [
        "",
        "== 汇总 ==",
        "只看字数的判定：" + "、".join(f"{k} {v} 份" for k, v in layouts.most_common()),
        "逐页归类：" + "、".join(f"{k} {v} 页" for k, v in kinds.most_common()),
        (
            f"会改判：{len(flipped)} 份；已按扫描处理但含扫描文字层 / 乱码页：{len(other)} 份；"
            f"整页背景图文字页：{sum(r.background_pages for r in ok)} 页"
        ),
    ]
    return "\n".join(out)


def write_csv(reports: list[FileReport], dest: str) -> None:
    """逐页特征另存 CSV，按真实分布调阈值用。"""
    with open(dest, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(
            [
                "文件",
                "只看字数的判定",
                "页",
                "字数",
                "图片覆盖",
                "隐形",
                "被盖住",
                "乱码",
                "归类",
            ]
        )
        for r in reports:
            if r.error is not None:
                continue
            for i, (layer, kind) in enumerate(r.pages, 1):
                w.writerow(
                    [
                        r.path,
                        _LAYOUT_NAMES[r.layout or "text"],
                        i,
                        layer.chars,
                        f"{layer.image_coverage:.3f}",
                        layer.invisible_chars,
                        layer.covered_chars,
                        layer.garbled_chars,
                        _KIND_NAMES[kind],
                    ]
                )


def main() -> None:
    parser = argparse.ArgumentParser(description="扫描文字层 / 乱码文字层诊断（#202）")
    parser.add_argument("root", help="案卷根目录或单份 PDF（如 /srv/eval-cases）")
    parser.add_argument("--csv", help="逐页特征另存到这个 CSV 文件")
    parser.add_argument(
        "--all-pages",
        action="store_true",
        help="逐页特征全部列出（默认每份最多 20 页）",
    )
    args = parser.parse_args()

    root = Path(args.root)
    if not root.exists():
        sys.exit(f"找不到：{root}")
    reports = [diagnose(p, root) for p in _pdf_files(root)]
    print(render(reports, root, None if args.all_pages else _DEFAULT_PAGE_ROWS))
    if args.csv:
        write_csv(reports, args.csv)
        print(f"\n逐页特征已另存：{args.csv}")


if __name__ == "__main__":
    main()
