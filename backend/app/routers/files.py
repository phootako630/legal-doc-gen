# POST /api/upload：接收上传文件，调度解析（PDF / Word；扫描件只暂存，交给 agent 按需 OCR；要看标题
# 才能认出类型的识别首页），返回每份文件的文本和元信息
# POST /api/upload/split：按律师确认的划分拆分合并文件，返回拆出的各份材料（结构同上传）
# GET /api/upload/progress?progress_id=<id>：该次上传的实时进度，供前端轮询渲染进度条
import logging
from typing import Any

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field, ValidationError

from app.services import run_log, title_ocr, upload_progress
from app.services.doc_types import DocType, PleadingKind
from app.services.error_category import UnsupportedFileError
from app.services.file_names import renamed_notes, unique_filenames
from app.services.file_parser import parse_file
from app.services.materials import material_status
from app.services.pdf_segments import Segment
from app.services.pdf_split import (
    MergedOrigin,
    SplitError,
    SplitPiece,
    StagedFileGone,
    page_ranges,
    split_pdf,
)

logger = logging.getLogger(__name__)

router = APIRouter()

# 不是文件本身的问题（服务器故障等）时给律师看的提示：异常原文是英文、律师也处理不了，只写日志
_SERVER_ERROR_HINT = "服务器处理该文件时出错，请稍后重试或联系管理员"


class PageText(BaseModel):
    page: int  # 页码，从 1 开始
    text: str  # 该页文本（可解析 PDF 为 PyMuPDF 逐页文本；扫描件为 OCR 逐页结果）


class ParsedFile(BaseModel):
    filename: str
    identified_type: DocType  # 系统识别的类型；上传页律师可改
    # 看着是律师写的文书、不是案件材料（这时 identified_type 为「未知」）：上传页提醒律师移除（#572）
    pleading: PleadingKind | None = None
    # 标题写明是移交清单（这时 identified_type 为「未知」），前端原样带回分析接口（#621）
    is_handover_list: bool = False
    text: str
    is_scanned: bool
    page_count: int
    # 逐页文本，供抽取值回原文定位到具体页码；旧客户端可不带，缺省空列表
    pages: list[PageText] = []
    # 扫描文字层页（#202）：扫描仪识别的文字，按需 OCR 读不到时才退回去用；旧客户端可不带
    scan_layer_pages: list[PageText] = []
    # 暂存字节的引用：扫描件供 agent 按需逐页 OCR；文字版 PDF 仅在 TEXT_PDF_STAGING_ENABLED 打开时有（#245，
    # 供审核时查看，不送 OCR）；Word 恒为 None。判断是否扫描件看 is_scanned，不看它
    file_id: str | None = None
    # 线上案件快照（#157）：原件内容的 sha256，前端原样带回分析接口；未开启快照时为 None
    source_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    # 是本次上传的第几个文件（0 起；解析失败的文件不在列表里）：前端据此找回手里的文件，显示缩略图、拆分
    upload_index: int | None = None
    # 看着像合并文件时建议的分段，律师在材料确认页核对后再拆；看不出时为空
    suggested_segments: list[Segment] = []
    # 从合并文件拆出的材料才有：合并文件名与每页的原页码，原样带回分析接口
    origin: MergedOrigin | None = None
    # 这份文字版材料里系统没有识别的页，显示在材料确认页这份材料下面
    unread_note: str | None = None


class UploadResponse(BaseModel):
    files: list[ParsedFile]
    can_proceed: bool
    missing_materials: list[str]
    warnings: list[str]
    # 每条 warnings 说的是本次上传的第几个文件（0 起）：律师移除那个文件时，前端据此去掉它的提示
    warning_indexes: list[int] = []
    # 同名材料自动编号的说明（#121）；旧客户端忽略
    renamed: list[str] = []
    # 每条 renamed 说的是本次上传的第几个文件（0 起），用法同 warning_indexes
    renamed_indexes: list[int] = []


class UploadProgress(BaseModel):
    active: bool
    filename: str | None
    file_index: int
    total_files: int
    stage: str  # '解析中' | 'OCR识别中'（识别扫描件首页）| ''
    done_pages: int  # 已识别的首页数，无论成败；只在「OCR识别中」有数
    total_pages: int  # 要识别首页的份数，同上


class SplitRequest(BaseModel):
    """拆分合并文件的请求（表单里的 request 字段，JSON）。"""

    filename: str  # 合并文件在本次上传里的名字（已按同名编号）
    pieces: list[SplitPiece]
    file_id: str | None = None  # 上传时已暂存的，凭它取回，不必再传一遍
    taken_names: list[str] = []  # 其余材料的文件名


class SplitResponse(BaseModel):
    files: list[ParsedFile]


_SPLIT_EXPIRED = "这份材料已过期清除，请重新上传后再拆分"


def unread_pages_note(unread: list[int], images: list[int]) -> str | None:
    """
    文字版材料里系统不识别的页：文字层不是原文的（扫描文字层、乱码文字层，#202），以及没有文字层的扫描页。
    上面的内容不会抽取，要让律师知道；没有这样的页时返回 None。
    """
    parts = []
    if unread:
        parts.append(f"第 {page_ranges(unread)} 页的文字是扫描时机器识别的或是乱码，系统没有采用")
    if images:
        parts.append(f"第 {page_ranges(images)} 页是扫描页，系统没有识别")
    if not parts:
        return None
    return (
        "；".join(parts)
        + "。这几页上的内容不会抽取，请打开这份材料的这几页核对；如果它们是另一份材料，请先拆分"
    )


def _to_parsed_file(result: dict[str, Any], upload_index: int | None = None) -> ParsedFile:
    note = unread_pages_note(result.pop("unread_pages", []), result.pop("image_pages", []))
    return ParsedFile(**result, unread_note=note, upload_index=upload_index)


@router.post("/upload", response_model=UploadResponse)
async def upload(
    files: list[UploadFile] = File(...),
    # 前端生成的进度 id：多人同时上传时各自的进度互不干扰；不带则不记录进度
    progress_id: str | None = Form(default=None, max_length=128),
    # 再次上传、补充材料时已有材料的文件名（含拆出来的），新材料与它们同名也要编号
    taken_names: list[str] = Form(default=[]),
) -> UploadResponse:
    """接收多个文件，解析后返回文本内容和类型识别结果。"""
    if not files:
        raise HTTPException(status_code=400, detail="请至少上传一个文件")

    parsed: list[ParsedFile] = []
    warnings: list[str] = []
    warning_indexes: list[int] = []
    untyped: list[title_ocr.PendingTitle] = []  # 要看首页标题才能认出类型的，全部解析完再一起识别（#604）

    with upload_progress.track(progress_id, total_files=len(files)):
        for idx, upload_file in enumerate(files, start=1):
            upload_progress.start_file(upload_file.filename or "未知文件", idx)
            try:
                result = await parse_file(upload_file, defer_title=True)
                title_unread = result.pop("title_unread", None)
                parsed.append(_to_parsed_file(result, upload_index=idx - 1))
                if title_unread:
                    untyped.append(title_ocr.PendingTitle(parsed[-1], title_unread, upload_file))
            except UnsupportedFileError as e:
                # 文件本身的问题（格式不支持、损坏、内容为空）：报错是写给律师看的中文说明，原样给出
                logger.warning("第 %d 份文件解析失败：%s", idx, type(e).__name__)
                warnings.append(f"{upload_file.filename}：解析失败 — {e}")
                warning_indexes.append(idx - 1)
            except Exception as e:  # noqa: BLE001 逐份兜底：任一文件的服务器端故障都转成律师可读的中文提示，不拦住整批
                # 服务器这边的故障（磁盘写满 OSError、内存不足 MemoryError 等）或代码问题：异常原文是英文、
                # 也不是律师能处理的，给中文通用提示；排查信息写日志。必须打印，否则只能靠猜。
                # 不记文件名与异常消息全文：案卷名常含当事人名称，OSError 消息里还带路径（#84 评审）
                detail = f"（errno={e.errno} {e.strerror}）" if isinstance(e, OSError) else ""
                logger.warning("第 %d 份文件解析失败：%s%s", idx, type(e).__name__, detail)
                warnings.append(f"{upload_file.filename}：解析失败 — {_SERVER_ERROR_HINT}")
                warning_indexes.append(idx - 1)
        await title_ocr.identify_scans(untyped)

    # 同名材料自动编号：出处、材料面板按文件名认文件，一次会话内须唯一（#121）
    names = unique_filenames([*taken_names, *(f.filename for f in parsed)])
    renamed: list[tuple[str, str]] = []
    renamed_indexes: list[int] = []
    for f, name in zip(parsed, names[len(taken_names):]):
        if name != f.filename:
            renamed.append((f.filename, name))
            renamed_indexes.append(f.upload_index)
            f.filename = name

    # 缺哪些材料、能否直接开始分析（与前端 lib/materials.ts、agent 清点节点同一口径）
    status = material_status(f.identified_type for f in parsed)

    return UploadResponse(
        files=parsed,
        can_proceed=status.can_proceed,
        missing_materials=status.missing,
        warnings=warnings,
        warning_indexes=warning_indexes,
        renamed=renamed_notes(renamed),
        renamed_indexes=renamed_indexes,
    )


@router.post("/upload/split", response_model=SplitResponse)
async def split(
    request: str = Form(...),
    file: UploadFile | None = File(default=None),
) -> SplitResponse:
    """
    拆分合并文件。上传时暂存过的凭 file_id 取回；文字版 PDF 在暂存开关（TEXT_PDF_STAGING_ENABLED）关闭时没有
    暂存，由前端把文件再传一次，拆完即弃，不为拆分扩大暂存范围。
    """
    try:
        req = SplitRequest.model_validate_json(request)
    except ValidationError as e:
        raise HTTPException(status_code=400, detail="拆分请求格式不正确，请刷新页面后重试") from e
    content = await file.read() if file is not None else None
    try:
        results = await split_pdf(
            req.filename, content, req.pieces, req.taken_names, req.file_id
        )
    except StagedFileGone as e:
        raise HTTPException(status_code=404, detail=_SPLIT_EXPIRED) from e
    except (SplitError, UnsupportedFileError) as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:
        # 不记文件名与异常原文（同上传）；给律师中文提示，材料确认页保留拆分前的状态，可重试
        logger.warning("拆分合并文件失败：%s", type(e).__name__)
        raise HTTPException(status_code=500, detail=_SERVER_ERROR_HINT) from e
    # 只记份数、页数与律师定的类型，不记文件名：看律师多常拆、扫描件占多少，决定要不要做扫描页自动分段
    run_log.log_event(
        "material_split",
        pages=[r["page_count"] for r in results],
        types=[p.type for p in req.pieces],
        scanned=[r["is_scanned"] for r in results],
    )
    return SplitResponse(files=[_to_parsed_file(r) for r in results])


@router.get("/upload/progress", response_model=UploadProgress)
async def get_upload_progress(
    progress_id: str | None = Query(default=None, max_length=128),
) -> UploadProgress:
    """返回指定上传任务的处理进度；未知或已结束的任务返回非活跃状态。"""
    return UploadProgress(**upload_progress.snapshot(progress_id))
