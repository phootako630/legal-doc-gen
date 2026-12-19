# POST /api/upload：接收上传文件，调度解析（PDF / Word；扫描件只暂存，交给 agent 按需 OCR），返回每份文件的文本和元信息
# GET /api/upload/progress?progress_id=<id>：该次上传的实时进度，供前端轮询渲染进度条
import logging

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field

from app.services import upload_progress
from app.services.error_category import UnsupportedFileError
from app.services.file_names import renamed_notes, unique_filenames
from app.services.file_parser import DocType, parse_file
from app.services.materials import material_status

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


class UploadResponse(BaseModel):
    files: list[ParsedFile]
    can_proceed: bool
    missing_materials: list[str]
    warnings: list[str]
    # 同名材料自动编号的说明（#121）；旧客户端忽略
    renamed: list[str] = []


class UploadProgress(BaseModel):
    active: bool
    filename: str | None
    file_index: int
    total_files: int
    stage: str  # '解析中' | ''（上传时不做 OCR，done_pages / total_pages 恒为 0，见 upload_progress）
    done_pages: int
    total_pages: int


def unread_pages_warning(filename: str, pages: list[int]) -> str:
    """文字版材料里文字层不是原文的页（扫描文字层、乱码文字层）系统不识别，上面的内容不会抽取（#202）。"""
    nums = "、".join(str(n) for n in pages)
    return (
        f"《{filename}》第 {nums} 页的文字是扫描时机器识别的或是乱码，系统没有采用，"
        "这几页上的内容不会抽取，请打开这份材料的这几页核对"
    )


@router.post("/upload", response_model=UploadResponse)
async def upload(
    files: list[UploadFile] = File(...),
    # 前端生成的进度 id：多人同时上传时各自的进度互不干扰；不带则不记录进度
    progress_id: str | None = Form(default=None, max_length=128),
) -> UploadResponse:
    """接收多个文件，解析后返回文本内容和类型识别结果。"""
    if not files:
        raise HTTPException(status_code=400, detail="请至少上传一个文件")

    parsed: list[ParsedFile] = []
    warnings: list[str] = []

    with upload_progress.track(progress_id, total_files=len(files)):
        for idx, upload_file in enumerate(files, start=1):
            upload_progress.start_file(upload_file.filename or "未知文件", idx)
            try:
                result = await parse_file(upload_file)
                if unread := result.pop("unread_pages", None):
                    warnings.append(unread_pages_warning(upload_file.filename or "未知文件", unread))
                parsed.append(ParsedFile(**result))
            except UnsupportedFileError as e:
                # 文件本身的问题（格式不支持、损坏、内容为空）：报错是写给律师看的中文说明，原样给出
                logger.warning("第 %d 份文件解析失败：%s", idx, type(e).__name__)
                warnings.append(f"{upload_file.filename}：解析失败 — {e}")
            except Exception as e:
                # 服务器这边的故障（磁盘写满 OSError、内存不足 MemoryError 等）或代码问题：异常原文是英文、
                # 也不是律师能处理的，给中文通用提示；排查信息写日志。必须打印，否则只能靠猜。
                # 不记文件名与异常消息全文：案卷名常含当事人名称，OSError 消息里还带路径（#84 评审）
                detail = f"（errno={e.errno} {e.strerror}）" if isinstance(e, OSError) else ""
                logger.warning("第 %d 份文件解析失败：%s%s", idx, type(e).__name__, detail)
                warnings.append(f"{upload_file.filename}：解析失败 — {_SERVER_ERROR_HINT}")

    # 同名材料自动编号：出处、材料面板按文件名认文件，一次会话内须唯一（#121）
    names, renamed = unique_filenames([f.filename for f in parsed])
    for f, name in zip(parsed, names):
        f.filename = name

    # 缺哪些材料、能否直接开始分析（与前端 lib/materials.ts、agent 清点节点同一口径）
    status = material_status(f.identified_type for f in parsed)

    return UploadResponse(
        files=parsed,
        can_proceed=status.can_proceed,
        missing_materials=status.missing,
        warnings=warnings,
        renamed=renamed_notes(renamed),
    )


@router.get("/upload/progress", response_model=UploadProgress)
async def get_upload_progress(
    progress_id: str | None = Query(default=None, max_length=128),
) -> UploadProgress:
    """返回指定上传任务的处理进度；未知或已结束的任务返回非活跃状态。"""
    return UploadProgress(**upload_progress.snapshot(progress_id))
