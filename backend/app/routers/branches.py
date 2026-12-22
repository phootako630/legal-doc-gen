# /api/branches：原告信息表的查看、下载（所有人）与上传更新、回退（仅管理员）。
#
# 更新分两步，防止传错文件把整张表覆盖：
#   1. POST /branches/preview 上传 Excel → 返回解析结果、校验问题、与当前版本的变更；
#   2. 管理员确认后 POST /branches 提交条目 → 服务端重新规范化与校验后保存（旧版存档）。
# 回退：GET /branches/history 列出历史版本，POST /branches/restore 把某一版恢复为当前表（恢复也先存档）。
# 校验：完全相同的重复行合并并提醒；缺名称、同名但内容不同阻止保存；信用代码校验位不符、
# 缺负责人或住址只提醒（branch_table.dedupe_entries / check_entries）。
# 更新、回退凭登录账号的管理员角色（routers/auth.py 的 require_admin）。
# 上传人：保存 / 回退时把当前登录账号（内部账号名）记入该版本，返回给页面时换成姓名
# （没补姓名的老账号显示原账号名）。未开启登录时（本地开发）记为空。
import asyncio
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel

from app import config
from app.routers.auth import current_user, require_admin
from app.services import auth_store
from app.services import branch_table as bt

router = APIRouter()

_MAX_TABLE_BYTES = 5 * 1024 * 1024


class BranchEntry(BaseModel):
    name: str
    credit_code: str = ""
    address: str = ""
    representative: str = ""
    phone: str = ""


class BranchTableResponse(BaseModel):
    entries: list[BranchEntry]
    updated_at: str | None
    source_file: str | None
    uploaded_by: str | None = None
    age_days: int | None
    stale: bool
    stale_days: int
    warnings: list[str]


class DiffChange(BaseModel):
    field: str
    label: str
    old: str
    new: str


class DiffItem(BaseModel):
    name: str
    kind: str  # added | removed | changed
    changes: list[DiffChange]


class PreviewResponse(BaseModel):
    source_file: str
    entries: list[BranchEntry]
    errors: list[str]
    warnings: list[str]
    diff: list[DiffItem]


class SaveRequest(BaseModel):
    entries: list[BranchEntry]
    source_file: str | None = None


class RestoreRequest(BaseModel):
    version_id: str


class HistoryItem(BaseModel):
    id: str
    updated_at: str | None
    source_file: str | None
    uploaded_by: str | None = None
    count: int


async def _uploader_names(usernames: set[str | None]) -> dict[str | None, str]:
    """内部账号名 → 显示的名字；没有记录上传人时不必查账号库。"""
    if not usernames - {None}:
        return {}
    users = await asyncio.to_thread(auth_store.list_users)
    return {u.username: u.shown_name for u in users}


async def _table_response(table: bt.BranchTable | None) -> BranchTableResponse:
    if table is None:
        return BranchTableResponse(
            entries=[],
            updated_at=None,
            source_file=None,
            age_days=None,
            stale=True,
            stale_days=config.BRANCH_TABLE_STALE_DAYS,
            warnings=[],
        )
    age = bt.age_days(table)
    names = await _uploader_names({table.uploaded_by})
    return BranchTableResponse(
        entries=[BranchEntry(**e) for e in table.entries],
        updated_at=table.updated_at,
        source_file=table.source_file,
        uploaded_by=names.get(table.uploaded_by, table.uploaded_by),
        age_days=age,
        stale=age is None or age > config.BRANCH_TABLE_STALE_DAYS,
        stale_days=config.BRANCH_TABLE_STALE_DAYS,
        warnings=bt.check_entries(table.entries).warnings,
    )


@router.get("/branches", response_model=BranchTableResponse)
async def get_branches() -> BranchTableResponse:
    """当前生效的原告信息表及更新时间（所有人可看）。"""
    return await _table_response(bt.load_table(config.BRANCH_INFO_PATH))


@router.get("/branches/export")
async def export_branches() -> Response:
    """下载当前表为 .xlsx（所有人可下载；表头与上传格式一致）。"""
    table = bt.load_table(config.BRANCH_INFO_PATH)
    if table is None:
        raise HTTPException(status_code=404, detail="尚未上传原告信息表")
    date = (table.updated_at or "")[:10]
    filename = f"原告信息表{('_' + date) if date else ''}.xlsx"
    return Response(
        content=bt.to_xlsx(table.entries),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"
        },
    )


@router.get("/branches/history", response_model=list[HistoryItem])
async def get_history() -> list[HistoryItem]:
    """历史版本列表（新 → 旧）。"""
    items = [HistoryItem(**h) for h in bt.list_history(config.BRANCH_HISTORY_DIR)]
    names = await _uploader_names({h.uploaded_by for h in items})
    for item in items:
        item.uploaded_by = names.get(item.uploaded_by, item.uploaded_by)
    return items


@router.post(
    "/branches/preview",
    response_model=PreviewResponse,
    dependencies=[Depends(require_admin)],
)
async def preview_branches(file: UploadFile = File(...)) -> PreviewResponse:
    """解析上传的 Excel，返回校验问题与相对当前版本的变更；此步不保存。"""
    content = await file.read()
    if len(content) > _MAX_TABLE_BYTES:
        raise HTTPException(status_code=400, detail="表格文件过大（上限 5MB）")
    filename = file.filename or "原告信息表"
    try:
        entries = bt.parse_table(filename, content)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    entries, merged = bt.dedupe_entries(entries)
    check = bt.check_entries(entries)
    current = bt.load_table(config.BRANCH_INFO_PATH)
    diff = bt.diff_entries(current.entries if current else [], entries)
    return PreviewResponse(
        source_file=filename,
        entries=[BranchEntry(**e) for e in entries],
        errors=check.errors,
        warnings=merged + check.warnings,
        diff=[DiffItem(**d) for d in diff],  # type: ignore[arg-type]
    )


@router.post(
    "/branches",
    response_model=BranchTableResponse,
    dependencies=[Depends(require_admin)],
)
async def save_branches(
    req: SaveRequest, user: str | None = Depends(current_user)
) -> BranchTableResponse:
    """保存为当前表（服务端重新规范化与校验；有错误拒绝保存）。"""
    entries, _ = bt.dedupe_entries(
        [bt.normalize_entry(e.model_dump()) for e in req.entries]
    )
    check = bt.check_entries(entries)
    if check.errors:
        raise HTTPException(status_code=400, detail="；".join(check.errors))
    table = bt.save_table(
        entries,
        req.source_file,
        config.BRANCH_INFO_PATH,
        config.BRANCH_HISTORY_DIR,
        uploaded_by=user,
    )
    return await _table_response(table)


@router.post(
    "/branches/restore",
    response_model=BranchTableResponse,
    dependencies=[Depends(require_admin)],
)
async def restore_branches(
    req: RestoreRequest, user: str | None = Depends(current_user)
) -> BranchTableResponse:
    """把某个历史版本恢复为当前表。"""
    try:
        table = bt.restore_table(
            req.version_id,
            config.BRANCH_INFO_PATH,
            config.BRANCH_HISTORY_DIR,
            uploaded_by=user,
        )
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    return await _table_response(table)
