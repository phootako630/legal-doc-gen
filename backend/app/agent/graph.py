# LangGraph 状态图：清点 → 抽取 → 校验(可 interrupt) → 结束
#
# interrupt/resume 的 checkpoint 存 SQLite（见 agent/checkpoint.py），服务重启后仍可恢复；
# 未来接 PostgreSQL 时替换 checkpointer 即可，节点/工具层零改动。
from __future__ import annotations

from langgraph.graph import END, StateGraph

from app.agent import checkpoint
from app.agent.nodes import (
    approval_ocr_node,
    case_contract_node,
    checklist_node,
    contract_choice_node,
    contract_scan_node,
    extract_node,
    ocr_augment_node,
    order_node,
    qty_check_node,
    report_ocr_node,
    retention_node,
    signature_ocr_node,
    validate_node,
)
from app.agent.state import GraphState
from app.services.run_log import traced_node

_graph = None
_graph_saver = None  # 编译所用的 saver；checkpoint 重连换了 saver 就要重新编译


async def get_graph():
    """编译并缓存单例图（checkpointer 为 SQLite，首次调用时建库）。"""
    global _graph, _graph_saver
    saver = await checkpoint.get_saver()
    if _graph is None or _graph_saver is not saver:
        builder = StateGraph(GraphState)
        # 节点名不能与状态 key 同名（LangGraph 限制），故清点节点取名 intake
        builder.add_node("approval_ocr", traced_node("approval_ocr", approval_ocr_node))
        builder.add_node("intake", traced_node("intake", checklist_node))
        # 有几份合同、其中有扫描件：识别开头几页，按合同编号认本案合同（#369），抽取和之后各步只看它
        builder.add_node("case_contract", traced_node("case_contract", case_contract_node))
        # 认不准时暂停请律师指定（#635）；律师选合并起诉、不确定的，不取扫描合同的内容，留空请律师核对
        builder.add_node("contract_choice", traced_node("contract_choice", contract_choice_node))
        # 律师指定了订单的：读出各份订单的台数、金额，校验时与审批表比对
        builder.add_node("orders", traced_node("orders", order_node))
        builder.add_node("extract", traced_node("extract", extract_node))
        # 按需 OCR：缺条款且有扫描合同时，逐页 OCR 定向补齐（命中即停）
        builder.add_node("ocr_augment", traced_node("ocr_augment", ocr_augment_node))
        # 扫描验收报告（手机拍照等）按需 OCR：取批准日期、安装地点、按设备代码数台数
        builder.add_node("report_ocr", traced_node("report_ocr", report_ocr_node))
        # 签约日期出自扫描签署页：签署栏专用识别，日期被印章遮挡时取我方盖章处日期（确认单（七）第 7 题）
        builder.add_node("signature_ocr", traced_node("signature_ocr", signature_ocr_node))
        # 台数核对：合同与验收报告台数不一致时补读合同设备清单数 VGE 家用电梯，仍对不上则暂停问律师
        builder.add_node("contract_scan", traced_node("contract_scan", contract_scan_node))
        builder.add_node("qty_check", traced_node("qty_check", qty_check_node))
        # 质保金确认：合同有质保金时暂停问律师起诉状写「支付至 X% 合同款」
        builder.add_node("retention", traced_node("retention", retention_node))
        builder.add_node("validate", traced_node("validate", validate_node))

        builder.set_entry_point("approval_ocr")
        builder.add_edge("approval_ocr", "intake")
        # 缺材料不终止：律师在上传页已选择「仍然分析」（#70）
        builder.add_edge("intake", "case_contract")
        builder.add_edge("case_contract", "contract_choice")
        builder.add_edge("contract_choice", "orders")
        builder.add_edge("orders", "extract")
        builder.add_edge("extract", "ocr_augment")
        builder.add_edge("ocr_augment", "report_ocr")
        # 签署栏复核排在验收报告 OCR 之后：不抢报告首页的页数（#172 评审）
        builder.add_edge("report_ocr", "signature_ocr")
        builder.add_edge("signature_ocr", "contract_scan")
        builder.add_edge("contract_scan", "qty_check")
        builder.add_edge("qty_check", "retention")
        builder.add_edge("retention", "validate")
        builder.add_edge("validate", END)

        _graph = builder.compile(checkpointer=saver)
        _graph_saver = saver
    return _graph


async def reset_graph() -> None:
    """丢弃缓存的图并关闭 checkpoint 连接（服务关闭 / 测试隔离用）。"""
    global _graph, _graph_saver
    _graph = _graph_saver = None
    await checkpoint.close()
