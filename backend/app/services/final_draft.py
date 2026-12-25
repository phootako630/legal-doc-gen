# 定稿（#452）：律师下载起诉状后自行修改（或确认不用修改）、实际使用的那一份文书，自愿交回，存进案件快照。
# 为什么留、留多久、谁能看：docs/adr/0003-keep-final-drafts.md。
#
# 放在该案件的快照目录里（布局见 case_snapshot.py）：
#   final_draft.json        交的是文件还是「未修改」、时间，以及交上时所对应的系统全文、最终字段和生成时间
#   final_draft-<编号>.docx  定稿原文件；不存原来的文件名，它常含当事人名称
# 与 case.json 分开：重新生成会整份改写 case.json；清理按 case.json 的修改时间算保留期，这里从不碰它，所以不延长。
#
# 归属只看快照里记的发起账号：案件 7 天到期后会话登记已清除，只有快照还知道是谁的。
# 与写案件快照不同，这里没存上要让律师知道：出错照常抛出，由路由说明。
from __future__ import annotations

import json
import logging
import os
import re
import time
import unicodedata
import uuid
from typing import Any, Literal

from pydantic import BaseModel

from app import config
from app.services import case_snapshot
from app.services.case_contract import mentions_contract_no
from app.services.docx_check import docx_text
from app.services.snapshot_store import write_bytes, write_text

logger = logging.getLogger(__name__)
_RECORD = "final_draft.json"
_DOCX_PREFIX = "final_draft-"

DraftStatus = Literal["none", "unmodified", "uploaded", "outdated"]


class FinalDraft(BaseModel):
    """一个案件的定稿状态。outdated：交上（或标记未修改）之后又重新生成过起诉状。"""

    status: DraftStatus
    at: float | None = None  # 什么时候交上、标记的


class NotSubmittable(Exception):
    """不存在、不是本人的、快照已清除、还没生成过起诉状：对外不区分。"""


class NeedsConfirmation(Exception):
    """文件里既没有本案合同编号，也没有被告名称，可能传成了别的案件。"""


def enabled() -> bool:
    return config.FINAL_DRAFT_ENABLED and config.SNAPSHOT_ENABLED


def _load_case(run_id: str, user: str | None) -> dict[str, Any]:
    case = case_snapshot.load(run_id)
    if case is None or case.get("owner") != user or not case.get("generated_at"):
        raise NotSubmittable
    return case


def _load_record(run_id: str) -> dict[str, Any] | None:
    try:
        with open(os.path.join(case_snapshot.case_dir(run_id), _RECORD), encoding="utf-8") as fh:
            return json.load(fh)
    except FileNotFoundError:
        return None


def state(run_id: str, user: str | None) -> FinalDraft | None:
    """定稿状态，页面据此显示入口；功能没开、或这个案件不能提交时为 None。读不出时也为 None，不影响案件列表。"""
    if not enabled():
        return None
    try:
        case, record = _load_case(run_id, user), _load_record(run_id)
        if record is None:
            return FinalDraft(status="none")
        current = record["generated_at"] == case["generated_at"]
        return FinalDraft(status=record["kind"] if current else "outdated", at=record["at"])
    except NotSubmittable:
        return None
    except (OSError, ValueError, KeyError, TypeError) as exc:
        logger.warning("读取定稿状态失败：%s", type(exc).__name__)
        return None


def submit(run_id: str, user: str | None, filename: str, content: bytes, confirmed: bool) -> FinalDraft:
    """存下定稿，换掉之前交的。文件不能用抛 UnsupportedFileError；认不出是本案的、律师又没确认过，抛 NeedsConfirmation。"""
    case = _load_case(run_id, user)
    text = docx_text(filename, content)
    if not confirmed and not _mentions_case(text, case["final"]):
        raise NeedsConfirmation
    return _store(run_id, user, "uploaded", content)


def mark_unmodified(run_id: str, user: str | None) -> FinalDraft:
    """律师没改，直接用了系统生成的那一份；之前交过文件的一并删掉。"""
    return _store(run_id, user, "unmodified", None)


def withdraw(run_id: str, user: str | None) -> FinalDraft:
    """撤回：删掉文件与记录。先删文件：中途出错时状态还在，律师能再撤一次。"""
    with case_snapshot.CASES_LOCK:
        _load_case(run_id, user)
        folder = case_snapshot.case_dir(run_id)
        _remove_docx(folder)
        try:
            os.remove(os.path.join(folder, _RECORD))
        except FileNotFoundError:
            pass
    return FinalDraft(status="none")


def _store(
    run_id: str, user: str | None, kind: Literal["unmodified", "uploaded"], content: bytes | None
) -> FinalDraft:
    # 同一案件一次只存一份，也不与到期清理同时进行：否则清理刚删掉的目录会被重新建出来，多留 180 天
    with case_snapshot.CASES_LOCK:
        case = _load_case(run_id, user)  # 检查文件期间可能到期清除、重新生成过，以现在的为准
        folder = case_snapshot.case_dir(run_id)
        previous = (_load_record(run_id) or {}).get("file")
        name = f"{_DOCX_PREFIX}{uuid.uuid4().hex}.docx" if content is not None else None
        record = {
            "kind": kind,
            "at": time.time(),
            "file": name,
            "generated_at": case["generated_at"],
            "final": case["final"],
            "system_text": case.get("system_text"),  # 功能打开之前生成的没有
        }
        try:
            if name and content is not None:
                write_bytes(os.path.join(folder, name), content)
            write_text(os.path.join(folder, _RECORD), json.dumps(record, ensure_ascii=False, indent=1))
        except BaseException:
            _remove_docx(folder, keep=previous)  # 没存上：之前交的还在，这次的不留
            raise
        _remove_docx(folder, keep=name)
    return FinalDraft(status=kind, at=record["at"])


def _remove_docx(folder: str, keep: str | None = None) -> None:
    """删掉定稿文件（keep 除外）和没写完的临时文件。"""
    for name in os.listdir(folder):
        unfinished = name.startswith(f"{_RECORD}.")
        if unfinished or (name.startswith(_DOCX_PREFIX) and name != keep):
            os.remove(os.path.join(folder, name))


def _plain(text: str) -> str:
    """只留文字和数字：空白、标点、全角半角写法不同的仍算相同。"""
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", text)).casefold()


# 名称后面接着「（南京）分公司」「第二工程分公司」的是分公司，与本公司是两个被告；中间隔着另一家「公司」的不是它的分公司
_NOT_BRANCH = r"(?!(?:[\s()]*(?!公司)\w){0,12}?[\s()]*分公司)"


def _mentions_name(text: str, name: str) -> bool:
    wanted = _plain(name)
    if len(wanted) < 2:  # 「无」这样的一个字，哪份文书里都有
        return False
    text = unicodedata.normalize("NFKC", text).casefold()
    return re.search(r"[\W_]*".join(map(re.escape, wanted)) + _NOT_BRANCH, text) is not None


def _mentions_case(text: str, final: dict[str, Any]) -> bool:
    """文字里有没有本案的合同编号或被告名称（以律师最终确认的为准；两项都空的认不出，也请律师确认）。"""

    def parts(key: str) -> list[str]:
        node = final.get(key)
        value = node.get("value") if isinstance(node, dict) else node
        return re.split(r"[、，,；;\n]", str(value or ""))  # 几个写在一栏里：有一个就算

    return any(mentions_contract_no(text, no) for no in parts("contract_no")) or any(
        _mentions_name(text, name) for name in parts("defendant_name")
    )
