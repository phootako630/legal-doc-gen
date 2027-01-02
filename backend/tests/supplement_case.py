# 补充材料（#598）各测试文件共用：按 (文件, 页) 给文字、记调用的假 OCR，按提示词回复的假模型，以及经 HTTP 接口上传、补充、
# 轮询、规整结果的函数。真实的 SQLite 与 agent 流程，材料、名称均为虚构。
import asyncio
import json
import os

from app.agent import checkpoint
from app.agent import nodes as nodes_mod
from app.agent.graph import get_graph
from app.services import file_store, run_log
from app.services.material_location import material_ref
from app.services.word_material import word_ref
from tests.test_my_cases import _async_client, _client

DEFENDANT = "虚构丁戊己置业有限公司"
CONTRACT_NO = "XX9000050"
APPROVAL_TEXT = f"审批表\n合同号：{CONTRACT_NO}\n客户名称：{DEFENDANT}\n合同总价 400000 元，已付 300000 元，未付 100000 元"
FILLER = "设备参数与安装要求，与付款、违约条款无关，文字足够长。"
PAYMENT = "第五条 付款：验收合格后30日内支付合同总价的95%。"
DISPUTE = "第七条 争议：向工程所在地人民法院提起诉讼。"
SIGNATURE = "以下无正文。甲方（盖章） 乙方（盖章） 签订日期：2022年2月26日"


def report_text(k: int) -> str:
    return (
        f"电梯监督检验报告\n| 设备品种 | 曳引驱动乘客电梯 | 设备代码 | 3110440100202300{k:04d} |\n"
        f"| 安装地点 | 某某市虚构路{k}号 | 检验结论 | 合格 |\n| 批 准：某某 | 日期：2023年3月{k}日 |\n"
    )


def contract_pages(qty: int = 4, no: str = CONTRACT_NO, total: int = 12) -> dict[int, str]:
    """条款都在前 5 页，后面是设备参数。"""
    pages = {n: f"虚构安装合同第{n}页：{FILLER}" for n in range(1, total + 1)}
    pages[1] = f"虚构小区电梯安装合同\n合同编号：{no}\n本合同约定安装电梯{qty}台，{FILLER}"
    pages[3] = f"{PAYMENT}{DISPUTE}"
    pages[4] = f"{SIGNATURE}，{FILLER}"
    return pages


class World:
    """各份扫描件每页写了什么、识别与模型怎么表现。calls 是送过识别的 (文件, 页)，按先后，重试的也在内。"""

    def __init__(self, monkeypatch, model):
        self.texts: dict[str, dict[int, str]] = {}
        self.calls: list[tuple[str, int]] = []
        self.fail: set[tuple[str, int]] = set()
        self.partial: set[tuple[str, int]] = set()
        self.down = False  # 识别服务不可用
        self.prompts: list[str] = []
        self.fields: dict = {}  # 抽取时另加、改掉的字段
        self.last_step: Exception | None = None  # 最后的校验出错
        model.reply = self._reply
        monkeypatch.setattr(nodes_mod, "ocr_page", self._ocr)
        monkeypatch.setattr(nodes_mod, "page_under_read", self._under_read)

    async def _ocr(self, pdf: bytes, n: int) -> str:
        name = pdf.decode().removeprefix("%PDF-")
        self.calls.append((name, n))
        if self.down or (name, n) in self.fail:
            raise RuntimeError(f"第 {n} 页 OCR 处理失败：连接被重置")
        return self.texts[name][n]

    async def _under_read(self, pdf: bytes, n: int, _text: str) -> bool:
        return (pdf.decode().removeprefix("%PDF-"), n) in self.partial

    def _reply(self, messages, json_mode=False):
        prompt = messages[0]["content"]
        if prompt == "核对":
            if self.last_step:
                raise self.last_step
            return "核对完"
        self.prompts.append(prompt)
        if prompt.startswith("# Prompt A-2b"):
            return self._clauses(prompt)
        given = {
            "defendant_name": DEFENDANT, "contract_no": CONTRACT_NO,
            "total_amount": 400000, "paid_amount": 300000, "unpaid_amount": 100000,
        } | self.fields
        return {k: {"value": v, "src": "《审批表.docx》"} for k, v in given.items()}

    @staticmethod
    def _clauses(prompt: str) -> dict:
        """定向抽取：只取读到的那几页里真有的。"""
        qty = prompt.split("安装电梯")[1].split("台")[0]
        found = {"elevator_qty_by_contract": qty}
        if PAYMENT in prompt:
            found |= {"payment_clause_text": "验收合格后30日内支付合同总价的95%", "payment_clause_location": "第五条"}
        if DISPUTE in prompt:
            found |= {"dispute_clause_text": "向工程所在地人民法院提起诉讼", "dispute_clause_location": "第七条"}
        if SIGNATURE in prompt:
            found |= {"contract_sign_date": "2022年2月26日", "contract_party_b": "虚构电梯公司"}
        return {k: {"value": v, "src": ""} for k, v in found.items()}

    def scan(self, name: str, kind: str, pages: dict[int, str], **extra) -> dict:
        self.texts[name] = pages
        return {
            "filename": name, "identified_type": kind, "is_scanned": True, "text": "", "pages": [],
            "page_count": len(pages), "file_id": file_store.put(f"%PDF-{name}".encode()), **extra,
        }

    def contract(self, name: str = "安装合同.pdf", **kw) -> dict:
        return self.scan(name, "合同", contract_pages(**kw))

    def report(self, k: int) -> dict:
        return self.scan(f"{k}号梯报告.pdf", "验收报告", {1: report_text(k)})

    def take_calls(self) -> list[tuple[str, int]]:
        calls, self.calls = self.calls, []
        return calls


def approval() -> dict:
    return {"filename": "审批表.docx", "identified_type": "审批表", "text": APPROVAL_TEXT}


def word(name: str, kind: str = "未知", text: str = "虚构的其他材料") -> dict:
    return {"filename": name, "identified_type": kind, "text": text}


def analyze(files: list[dict], user: str = "jia", internet: bool = True) -> dict:
    res = _client(user).post("/api/analyze", json={"files": files, "internet_allowed": internet})
    assert res.status_code == 200, res.text
    return res.json()


def opened(run_id: str, user: str = "jia") -> dict:
    res = _client(user).get(f"/api/case/{run_id}")
    assert res.status_code == 200, res.text
    return res.json()


def materials(run_id: str, user: str = "jia") -> dict:
    res = _client(user).get(f"/api/case/{run_id}/materials")
    assert res.status_code == 200, res.text
    return res.json()


def request(run_id: str, add=(), drop=(), retype=None) -> dict:
    """补充页默认的提交：按 included 勾选，drop 是去掉的文件名，retype 是 {文件名: 新类型}。"""
    listed = materials(run_id)
    return {
        "version": listed["version"],
        "kept": [
            {"id": m["id"], "identified_type": (retype or {}).get(m["filename"], m["identified_type"])}
            for m in listed["materials"]
            if m["included"] and m["filename"] not in drop
        ],
        "seen": [m["id"] for m in listed["materials"]],
        "added": list(add),
    }


async def post_and_wait(client, run_id: str, body: dict) -> dict:
    res = await client.post(f"/api/case/{run_id}/supplement", json=body)
    assert res.status_code == 204, res.text
    return await wait(client, run_id)


async def wait(client, run_id: str) -> dict:
    for _ in range(1000):
        if not (await client.get(f"/api/case/{run_id}/progress")).json()["active"]:
            return (await client.get(f"/api/case/{run_id}")).json()
        await asyncio.sleep(0.01)
    raise AssertionError("等待超时")


def play(scenario):
    return asyncio.run(asyncio.wait_for(scenario, timeout=30))


def supplement(run_id: str, add=(), drop=(), retype=None, user: str = "jia") -> dict:
    """补充材料并等到分析结束，返回案件。"""
    body = request(run_id, add, drop, retype)

    async def go():
        async with _async_client(user) as c:
            return await post_and_wait(c, run_id, body)

    return play(go())


def post(run_id: str, body: dict, user: str = "jia"):
    """提交补充，不等分析。"""
    return _client(user).post(f"/api/case/{run_id}/supplement", json=body)


def fail(world: World, run_id: str, add=(), **change) -> dict:
    """补充一次，最后一步出错。"""
    world.last_step = RuntimeError("虚构的模型故障")
    case = supplement(run_id, add, **change)
    world.last_step = None
    assert case["supplement_failed"] is True
    return case


def events(name: str) -> list[dict]:
    """运行日志里的这种记录。"""
    with open(run_log.RUN_LOG_PATH, encoding="utf-8") as f:
        return [e for e in map(json.loads, f) if e["event"] == name]


def graph_values(run_id: str) -> dict:
    """案件当前结果的图状态。"""

    async def read():
        graph = await get_graph()
        config = checkpoint.thread_config(await checkpoint.graph_thread(run_id))
        return (await graph.aget_state(config)).values

    return asyncio.run(read())


# 两个案件本来就不同的项：编号、版本、时间，和只在补充过的案件里有的说明
_OWN = {
    "run_id", "version", "edits", "expires_at", "generated_version", "generated_before_supplement", "supplement_changes",
    "supplement_failed", "supplement_failure", "failed_contract_choice", "edits_before_choice",
}


def result(case: dict) -> tuple[dict, list[dict]]:
    """案件详情与图里的材料，去掉本来就不同的、把暂存编号和材料引用换成文件名：补充后的与一次传齐的应当完全相同。"""
    files = graph_values(case["run_id"])["files"]
    text = json.dumps([{k: v for k, v in case.items() if k not in _OWN}, files], ensure_ascii=False, sort_keys=True)
    for i, f in enumerate(files):
        text = text.replace(word_ref(case["run_id"], i), f"<{f['filename']}>")
        if f.get("file_id"):
            text = text.replace(material_ref(case["run_id"], f["file_id"]), f"<{f['filename']}>")
            text = text.replace(f["file_id"], f"<{f['filename']}>")
    return tuple(json.loads(text.replace(case["run_id"], "<案件>")))


def staged(*files: dict) -> list[bool]:
    """这几份的暂存文件还在不在。"""
    return [os.path.exists(os.path.join(file_store.UPLOAD_DIR, f["file_id"])) for f in files]
