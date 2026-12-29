# POST /api/validate：审核页律师改字段后重算「系统核对」（#216），只跑确定性代码校验，不调模型。
#
# 入参与 /api/generate 的 validated_json 同形（审核页当前字段，含律师修改）；返回的 validations 与
# 分析结果里的 validations 同一序列化格式（validators.check_to_dict）。重算逻辑见 services/review_checks.py：
# 与起诉状渲染判冲突用同一份预处理后的字段，面板结论与起诉状一致。
# 带 run_id 且会话可访问时，连同读材料原文的提醒、材料是否齐全一起重算；否则只算字段级校验，
# 前端保留其余几项分析时的结论。系统按律师的修改重新推出的字段（值、出处）与它们的材料定位一并返回（#422），
# 审核页据此更新律师没改过的行。律师改过的行另给一份：没改这一项时系统会推出什么，审核页只用它显示来源（#541），
# 与起诉状要用的那些分开返回，不混用。登录由全局中间件把关（routers/auth.py）。不记接口运行日志：律师每改一处就调一次。
from fastapi import APIRouter
from pydantic import BaseModel

from app.agent.runner import refreshed_locations, review_materials
from app.services import run_log
from app.services.derived_fields import contract_unclear_fields
from app.services.review_checks import Recheck, recheck, recheck_edited
from app.services.validators import check_to_dict

router = APIRouter()


class ValidateRequest(BaseModel):
    validated_json: dict  # type: ignore[type-arg]
    # 可选：关联 agent 会话，据此读上传材料与清点结论（缺省或会话已过期则只算字段级校验）
    run_id: str | None = None
    # 可选：律师在审核页改过的字段在分析结果里的原样（validated_json 里已换成律师的值和出处，看不到了），
    # 只用来推它们的来源；不带时 edited_* 两项为空。断点里律师定过、审核页没再改的不在里面
    edited_originals: dict[str, dict] = {}  # type: ignore[type-arg]


class ValidateResponse(BaseModel):
    validations: list[dict]  # type: ignore[type-arg]
    # 重新推出后与提交时不同的字段，形状同案件状态的 extracted_fields，起诉状写的就是这些；律师改过的字段不在里面
    refreshed_fields: dict[str, dict]  # type: ignore[type-arg]
    # 上面这些字段的材料定位，形状同案件状态的 material_locations；判为冲突的不给，沿用分析时的来源列表
    refreshed_locations: dict[str, dict]  # type: ignore[type-arg]
    # 律师改过的字段，假如没改这一项、按律师其他的修改会推出什么（与分析时不同才有）与相应的材料定位，形状同上两项。
    # 只用来显示来源：值不是律师改的那个，不能写进起诉状、不能当成当前的值
    edited_refreshed_fields: dict[str, dict]  # type: ignore[type-arg]
    edited_refreshed_locations: dict[str, dict]  # type: ignore[type-arg]
    # 仍受「分不清本案合同」影响的字段，形状同案件状态的 contract_unclear.fields。律师改过的按系统的来源算：填好的
    # 审核页不再列（状态已正常），清空的仍归在这一件事里
    contract_unclear_fields: list[str]


@router.post("/validate", response_model=ValidateResponse)
async def validate(req: ValidateRequest) -> ValidateResponse:
    """按审核页当前字段重算确定性校验（非 LLM），返回最新结论、系统重新推出的字段，以及律师改过的字段的来源（只用来显示）。"""
    materials = await review_materials(req.run_id, run_log.current_user()) if req.run_id else None
    files, checklist = materials if materials else (None, None)

    async def located(result: Recheck) -> dict:
        """重新推出的字段的材料定位：按同一次推算的全部字段与校验结论找。"""
        validations = [check_to_dict(c) for c in result.checks]
        return await refreshed_locations(
            req.run_id or "", result.fields, set(result.refreshed), files or [], validations
        )

    current = recheck(req.validated_json, files, checklist)
    edited_fields: dict[str, dict] = {}
    edited_locations: dict[str, dict] = {}
    for edited in recheck_edited(req.validated_json, req.edited_originals, files, checklist):
        edited_fields |= edited.refreshed
        edited_locations |= await located(edited)
    return ValidateResponse(
        validations=[check_to_dict(c) for c in current.checks],
        refreshed_fields=current.refreshed,
        refreshed_locations=await located(current),
        edited_refreshed_fields=edited_fields,
        edited_refreshed_locations=edited_locations,
        contract_unclear_fields=contract_unclear_fields({**current.fields, **req.edited_originals, **edited_fields}),
    )
