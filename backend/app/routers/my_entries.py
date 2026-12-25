# /api/my-entries：律师看管理员指派给自己的登记（#413），点「已收到」让管理员知道看到了（#438）；别的都不能改。
#
# 与管理员的 /api/register 分开：按登录账号在后端过滤，只返回律所同意给律师看的几项（docs/adr/0002）。
# 备注是管理员按「律师看不到」写的，实际由谁办理、要核对的是哪个案件都可能牵涉别人的案件，一律不返回。
import asyncio
import time
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.agent import register_sync
from app.routers.auth import current_user
from app.services import register_store
from app.services.register_match import EntryView, Status, cn_date

router = APIRouter()


class MyEntry(BaseModel):
    id: str
    defendant: str
    contract_no: str
    received_on: date
    status: Status
    started_at: float | None
    generated_at: float | None
    overdue: bool
    by_other: bool  # 状态所依据的案件不是本人发起的
    awaiting_receipt: bool  # 要本人点「已收到」


class MyEntriesResponse(BaseModel):
    today: date
    entries: list[MyEntry]
    synced: bool  # False：案件信息没能全部更新，状态可能不是最新


def _my_entry(view: EntryView, user: str) -> MyEntry:
    e, case = view.entry, view.case
    return MyEntry(
        id=e.id,
        defendant=e.defendant,
        contract_no=e.contract_no,
        received_on=e.received_on,
        status=view.status,
        started_at=case.started_at if case else None,
        generated_at=case.generated_at if case else None,
        overdue=view.overdue,
        by_other=case is not None and case.owner != user,
        awaiting_receipt=view.awaiting_receipt,
    )


@router.get("/my-entries", response_model=MyEntriesResponse)
async def get_my_entries(user: Annotated[str | None, Depends(current_user)]) -> MyEntriesResponse:
    now = time.time()
    if user is None:  # 本地未开启登录：没有「自己」，不能把没指派的当成自己的
        return MyEntriesResponse(today=cn_date(now), entries=[], synced=True)
    synced = await register_sync.sync()
    view = await asyncio.to_thread(register_store.load_view, now)
    mine = [_my_entry(v, user) for v in view.entries if v.entry.assignee == user]
    return MyEntriesResponse(today=cn_date(now), entries=mine, synced=synced)


@router.post("/my-entries/{entry_id}/receipt", status_code=204)
def acknowledge(entry_id: str, user: Annotated[str | None, Depends(current_user)]) -> None:
    """本人点「已收到」。登记已改派、删除或本来就不是本人的，一律 404。"""
    try:
        register_store.acknowledge(entry_id, user or "")  # 本地未开启登录时没有本人，对不上任何指派
    except register_store.EntryNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
