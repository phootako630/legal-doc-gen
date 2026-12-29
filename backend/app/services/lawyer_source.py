# 律师已确认 / 改过的字段（#221）：按字段出处 src 是否以「律师」开头判断，各处统一调用这里。
#
# 律师写回字段时出处有三种写法，都以「律师」开头：
# - 「律师确认」：断点里律师选定的值（nodes._lawyer_answer，台数确认与支付比例共用；
#   留空时写「律师确认：系统提问时留空」，值为空）
# - 「律师确认修改」：冲突断点律师给出的取值（nodes._apply_decisions；留空的写「律师确认修改：冲突确认时留空」）
# - 「律师人工确认修改」：审核页律师编辑过的值（前端 frontend/src/lib/build-review-fields.ts 的 applyEditMap，生成起诉状与审核页重算校验共用）
# 留空的两句只写当时留空，不写「待补充」（#589）：律师在审核页补填后，来源一栏显示的仍是这一句。之前存下的案件写的是
# 「律师确认：暂不确定，待补充」「律师确认修改：冲突确认时留空，待补充」，同样以「律师」开头，照旧认得出。
# 写回措辞改了（不再以「律师」开头）时，这里与上述写回处一起改。
#
# 只看出处，不看值：律师把值清空（审核页删掉、断点里留空）也算律师已确认——派生字段不再覆盖、
# 断点不再重问。需要律师给出具体取值的地方（如 validators.check_elevator_qty 的「律师已确认按 N 台」）
# 由调用方自己再看值，值为空按未确认处理。
# 派生字段照抄上游时会把「律师…」出处一并抄来，那不是律师改的这一栏：derived_fields.apply_derived_fields 统一改写（#433）。
from __future__ import annotations

# 律师写回的出处前缀
LAWYER_SRC_PREFIX = "律师"
# 节点上只说明「值在材料哪里」的键：写回时只换了值和出处，这些还是改之前那个值的
# （src_ 开头的三个见 extraction._SRC_REWRITE_MARK_KEYS）。channel 与 unrecognized_standard、strategic_ref 等标记不在内：
# 派生规则与校验要按它们判断，去掉了推出的值会变
_OLD_LOCATION_KEYS = frozenset({
    "page", "anchor", "anchor_literal", "source_file", "source_candidates", "verified", "confidence",
    "src_file_cited_by_model", "src_spot_cited_by_model", "src_file_by_system",
})


def is_lawyer_src(src: object) -> bool:
    """出处以「律师」开头：律师确认 / 改过的取值。src 为空或 None 时为 False。"""
    return str(src or "").startswith(LAWYER_SRC_PREFIX)


def is_lawyer_confirmed(node: object) -> bool:
    """字段（{"value", "src", ...}）由律师确认 / 改过：出处以「律师」开头，不看值；非 dict 为 False。"""
    return isinstance(node, dict) and is_lawyer_src(node.get("src"))


def without_old_location(node: object) -> object:
    """律师确认 / 改过的字段去掉旧值的页码、来源文件等，免得带到由它推出的字段上（#422）；其余字段原样返回。"""
    if not (isinstance(node, dict) and is_lawyer_confirmed(node)):
        return node
    return {k: v for k, v in node.items() if k not in _OLD_LOCATION_KEYS}
