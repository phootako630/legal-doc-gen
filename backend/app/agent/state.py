# CaseState：贯穿 analyze/resume 的 agent 会话状态（v2 agentic）
#
# 图内部用 TypedDict（LangGraph 对 dict 状态支持最好，节点返回部分更新）；
# 对外 API 用 Pydantic 的 CaseState/PendingDecision 做响应契约。
from __future__ import annotations

from typing import Annotated, Any, Literal, TypedDict

from pydantic import BaseModel, Field, SerializerFunctionWrapHandler, model_serializer

from app.services.derived_fields import DerivedSource, RuleSource
from app.services.final_draft import FinalDraft
from app.services.material_highlight import NoBoxReason
from app.services.supplement_changes import SupplementChange


class GraphState(TypedDict, total=False):
    """LangGraph 图状态（内部）。节点按需读写、返回部分字段更新。"""

    # 输入
    files: list[dict]              # 每项含 filename/text/is_scanned/identified_type
    #                                有几份合同时另有认本案合同的结论；读材料用 case_contract.case_files（不含不读的类型）
    internet_allowed: bool
    scanned_filenames: list[str]
    # 各份原件内容的 sha256，与最初上传的 files 逐份对应，没存下原件的为 None。单放一项、不放进 files：提示词须与 eval
    # 回放时一致，节点不读。升级前开始的分析没有这一项
    source_ids: list[str | None]

    # 中间产物
    checklist: dict                # 材料清点结果
    extracted_fields: dict         # 抽取字段
    validations: list[dict]        # 确定性校验结论
    readiness: int                 # 起诉状就绪度 0–100
    pending: dict | None           # 命中的待决断点（None 表示无）
    ocr_pages_used: int            # 本次分析已送 OCR 的页数（各 OCR 节点共用总上限）

    # 补充材料（或改选本案合同）后重跑才有（services/ocr_reuse）：之前识别过的页 {暂存编号: [页, …]}，只有识别那一层取用
    ocr_done: dict[str, list[dict]]
    # 从头重跑、本案合同以律师的选择为准的（#635）才有：当时列出的几份合同，见 contract_choice.chosen_contracts
    chosen_contracts: list[dict]


# ── 对外 API 契约（Pydantic）─────────────────────────────────────────────────
PendingKind = Literal["missing", "conflict", "confirm", "contract"]


class ConflictOption(BaseModel):
    """冲突断点里一个字段的候选值（#70）：value 可直接回填，source 是给律师看的出处文字。"""

    value: str
    source: str
    # 结构化来源（#255）：值取自哪些抽取字段，材料面板按这些字段的材料定位显示候选的来源；推算值为空列表。
    # 升级前的会话（checkpoint 里的候选没有这一项）为 None，前端退回显示 source 文字
    source_fields: list[str] | None = None


class ContractOption(BaseModel):
    """「本案是哪份合同」断点（#635）里可选的一份合同。同一案件里文件名不重复，答案以文件名指代。"""

    filename: str
    is_scanned: bool
    page_count: int


class PendingDecision(BaseModel):
    """agent 命中的待决断点（interrupt）——抛给前端审核页让律师决定。"""

    kind: PendingKind
    question: str                  # 中文，问律师
    options: list[str] = []        # 冲突时的候选值（可空，律师自由编辑）
    option_notes: dict[str, str] = {}  # options 里的值选了是什么意思（如 90% → 不含质保金），没有说明的不在里面
    field_keys: list[str] = []     # 涉及的字段 key
    # 冲突断点：各字段的候选值及来源 {字段 key: [ConflictOption]}；options 是所有字段共用的候选
    field_options: dict[str, list[ConflictOption]] = {}
    # 补充材料（或改选本案合同）后重新问的断点（#598）：律师之前给这几栏定的值 {字段 key: 取值}，取审核页的修改，没有改过的
    # 取上次断点答案。没定过的不在里面，当时留空的为空串。只供显示，不当作这次的答案
    previous_values: dict[str, str] = {}
    # kind 为 contract 时可选的几份合同；答案的形状见 services/contract_choice
    contracts: list[ContractOption] = []


class HighlightBox(BaseModel):
    """
    材料页上的一个高亮框（#252）：PDF 用户空间坐标，单位 pt，原点在页面左下角、y 向上，不随页面旋转变
    （同 PDF 的 /Rect）。x0 < x1，y0 < y1。
    """

    x0: float
    y0: float
    x1: float
    y1: float


class WordTextRange(BaseModel):
    """Word 解析文字里的一段 [start, end)，按 UTF-16 下标（前端 JavaScript 字符串的下标）。"""

    start: int
    end: int


class WordText(BaseModel):
    """
    出处是 Word 的定位（#247）：材料面板显示系统解析出的文字（GET /api/case/{run_id}/material/{material}/text），
    不是 PDF 页。口径见 services/word_material。
    """

    # 字段值在文字里的位置（逐字命中的、锚定取的那一处）；不标时为 None
    mark: WordTextRange | None = None
    others: int = 0  # 文中另有几处相同文字
    # 值命中却不标的原因：equivalent 原文写法不同（等价命中）；not_located 未能标出位置；标了、或原文未找到时为 None
    unmarked: Literal["equivalent", "not_located"] | None = None


def _omit_word_none(
    model: BaseModel, handler: SerializerFunctionWrapHandler
) -> dict[str, Any]:
    """不是 Word 的定位不输出 word：PDF 的响应与以前一致。"""
    data = handler(model)
    if data.get("word") is None:
        data.pop("word", None)
    return data


class MaterialLocation(BaseModel):
    """审核字段的材料定位（#246）：律师点字段时材料面板跳到哪份上传材料的第几页。"""

    # 会话内的不透明材料引用，材料下载接口 GET /api/case/{run_id}/material/{material} 用；不含文件名、不是暂存编号
    material: str
    page: int  # 材料第 N 页（1 起）
    # 定位依据，与审核页显示的状态一致：normal 审核页显示「正常」、ocr_uncertain 审核页显示「待核实」（扫描件出处补标了
    # 「OCR识别，请核实」），值都在这一页命中；not_found 值回原文没找到（审核页「待核实」，出处「原文未找到」，#254），
    # 这一页是模型在出处里写的页。冲突见 ConflictLocation，多份同等命中、派生见 SameHitLocation、DerivedLocation；
    # 缺失见 MissingFieldLocation
    reason: Literal["normal", "ocr_uncertain", "not_found"] = "normal"
    # 命中位置的高亮框（#252）：出处页是文字页、值在文字层里逐字搜得到坐标时给，跨行时每行一个；这一页命中多处时
    # 每处都框出，按命中在文字里的先后排列。扫描页、等价命中、文字页上搜不中的、原文未找到的为空，材料面板只跳页
    # （见 services/material_highlight）
    boxes: list[HighlightBox] = []
    # 画框说明（#256）：只给分类和计数，不含取值。hits 画上框的命中处数（大于 1 时材料面板说明「本页有 N 处相同
    # 文字」）；no_box 值在这一页命中却没画框的原因——equivalent 原文写法与左侧内容不同（金额、日期、台数、条款号按
    # 等价命中），no_coords 文字页上没找到坐标（含升级前没记字面命中的字段），scanned 扫描页。画了框、原文未找到、
    # 读文字层出错或暂存材料已清除时为 None
    hits: int = 0
    no_box: NoBoxReason | None = None
    # 出处是 Word 时给（#247）：material 是 Word 的引用，page 固定为 1，材料面板显示解析出的文字；PDF 的定位不给
    word: WordText | None = None

    @model_serializer(mode="wrap")
    def _serialize(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        return _omit_word_none(self, handler)


class SameHitMaterial(BaseModel):
    """
    多份材料同等命中的字段的一份候选材料（#256）：值在这份材料的哪一页命中，画框口径同 MaterialLocation。
    材料面板打不开的材料（暂存开关关闭时的文字版 PDF）material 为 None，只列名字；Word 带 word（#247）。
    """

    name: str  # 上传材料的文件名，材料面板的小标签上显示；不进 URL
    # 模型原本在出处里写的那份（extraction.model_cited_file）。出处被锚定改写过时，它可能不是出处现在写的那份：
    # 补读后才命中、出处没改回（PR #434 维护者决定，选 A），这时另带 cited_at_extraction。模型写的文件不在候选里、
    # 没写文件、或升级前的节点认不出时（#354），没有一份为 True
    chosen: bool = False
    # chosen 的那份不是出处现在写的那份时为 True：材料面板标「最初所写」，不标「系统所选」；其余候选不输出
    cited_at_extraction: bool = False
    material: str | None = None
    page: int | None = None  # 值在这份材料命中的页（1 起）；材料打不开或这份材料没分页时为 None
    boxes: list[HighlightBox] = []
    hits: int = 0
    no_box: NoBoxReason | None = None
    # 这份是 Word 时给（#247，同 MaterialLocation.word）：材料面板显示解析文字；其余材料不输出
    word: WordText | None = None

    @model_serializer(mode="wrap")
    def _serialize(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        data = _omit_word_none(self, handler)
        if not data.get("cited_at_extraction"):
            data.pop("cited_at_extraction", None)
        return data


class SameHitLocation(BaseModel):
    """
    值同等质量地命中几份上传材料的字段（#256）：选哪份不是原文核实出的来源。模型原本在出处里写的那份（chosen）在候选里
    时排第一：就是出处现在写的那份时标「系统所选」，出处被改写成别的那份时标「最初所写」（cited_at_extraction）；
    其余按上传顺序。律师在材料面板逐份切换查看。
    派生字段沿用的上游字段同等命中时（#354），派生字段也给这一种，候选是上游的，另带 source，材料面板注明值是推出来的；
    上游字段自己的不输出 source。沿用上游出处的只有按规则推出的派生字段（derived_fields._with_cite），source 只会是
    rule（material_location.locate_noted_fields 只给这种列上游候选）；原告信息表、律师固定号码类不沿用上游出处。
    """

    reason: Literal["same_hit"] = "same_hit"
    candidates: list[SameHitMaterial] = []
    source: RuleSource | None = None

    @model_serializer(mode="wrap")
    def _serialize(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        data = handler(self)
        if data.get("source") is None:
            data.pop("source", None)
        return data


class DerivedLocation(BaseModel):
    """
    派生字段（#256）：材料面板按值从哪来说明（PR #314 维护者决定第 1 点）。source 为 rule 按律师确认的规则推出
    （违约金、起算日、管辖法院等）、plaintiff_table 取自《原告信息表》、lawyer_fixed 律师给定的固定值（原告电话），
    归类见 services/derived_fields.DERIVED_SOURCES。
    出处沿用了上游字段的材料与页码（被告名称、原告名称等「以合同为准」的值，见 material_location._derived_page）时
    另给 material、page：材料面板跳到这一页、注明按规则取自这里，只跳页不画框；没有时不输出，面板提示在预览页核对（没有填值的提示看来源）。
    """

    reason: Literal["derived"] = "derived"
    source: DerivedSource = "rule"
    material: str | None = None  # 同 MaterialLocation.material
    page: int | None = None
    # 出处只写「签章页」「封面」等、没写页码时为 True：page 是上游值回原文锚定命中的页（名称第一次出现的那页、
    # 违约条款原文所在页），不一定是出处说的位置，材料面板换一句提示请律师对照。
    # 出处写了页码、或没有 page 时不输出（老格式不变）
    page_from_anchor: Literal[True] | None = None

    @model_serializer(mode="wrap")
    def _serialize(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        data = handler(self)
        if data.get("material") is None or data.get("page") is None:
            data.pop("material", None)
            data.pop("page", None)
            data.pop("page_from_anchor", None)
        if data.get("page_from_anchor") is None:
            data.pop("page_from_anchor", None)
        return data


class MaterialReads(BaseModel):
    """一份上传材料系统读过 / 没读过的页（#254，口径见 services/page_reads）。"""

    name: str  # 上传材料的文件名，材料面板列表里显示；不进 URL
    # 会话内的不透明材料引用；材料面板打不开的材料（暂存开关关闭时的文字版 PDF，#253）为 None，只列页、不能跳
    material: str | None = None
    read: list[int] = []  # 读过的页码，升序
    unread: list[int] = []  # 没读过的页码，升序（页数上限没识别、退回去用的扫描文字层页等）
    # Word（#247）为 True：material 是 Word 的引用，材料面板显示解析出的文字；其余材料不输出
    word: Literal[True] | None = None

    @model_serializer(mode="wrap")
    def _serialize(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        return _omit_word_none(self, handler)


class MissingFieldLocation(BaseModel):
    """缺失字段的材料定位（#254）：没有页可跳，列出每份上传材料读过 / 没读过的页，律师点页码跳过去自己找。"""

    reason: Literal["missing"] = "missing"
    materials: list[MaterialReads] = []


class UnviewableLocation(BaseModel):
    """
    原文未找到、又没有可跳页的字段（#254，PR #299 维护者决定第 3 点）：材料面板按原因提示。cannot_open 出处写的
    材料在本案里、但材料面板打不开；no_page 出处没写页码、页码超出页数或写的材料对不上本案材料。
    """

    reason: Literal["not_found_unviewable"] = "not_found_unviewable"
    cause: Literal["no_page", "cannot_open"]


class ConflictSource(BaseModel):
    """
    冲突字段的一个来源（#255）：材料面板的一个小标签。来源字段的值命中或原文未找到时带材料、页码（口径同
    MaterialLocation），定不到页时只有字段 key，材料面板显示该字段的出处文字。
    """

    field: str  # 来源字段 key（如 elevator_qty_by_contract）；断点候选的 source_fields 按它对上
    name: str | None = None  # 上传材料的文件名，小标签上显示；不进 URL。定不到页时为 None
    material: str | None = None  # 会话内的不透明材料引用；定不到页时为 None
    page: int | None = None  # 材料第 N 页（1 起）
    reason: Literal["normal", "ocr_uncertain", "not_found"] | None = None
    boxes: list[HighlightBox] = []  # 画框规则同 MaterialLocation.boxes（services/material_highlight）
    # 来源是 Word 时给（#247，同 MaterialLocation.word）：标签切换后显示 Word 解析文字；其余来源不输出
    word: WordText | None = None

    @model_serializer(mode="wrap")
    def _serialize(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        return _omit_word_none(self, handler)


class ConflictLocation(BaseModel):
    """冲突字段的材料定位（#255）：按来源分小标签，律师逐个切换查看；没有一个来源有值时为空列表。"""

    reason: Literal["conflict"] = "conflict"
    sources: list[ConflictSource] = []


class MergedMaterial(BaseModel):
    """从合并文件拆出的一份材料：审核页据此在「材料第 N 页」旁显示它是合并文件的第几页。"""

    name: str  # 拆出的材料文件名（字段的 source_file 按它对上）
    material: str | None = None  # 会话内的不透明材料引用；材料面板打不开时为 None
    merged_name: str  # 合并文件名
    pages: list[int]  # 这份材料的每一页是合并文件的第几页


# 案件状态（#359）：不落盘，每次由 runner.read_case 按真实进度推出。analyzing 分析中（含处理断点作答），
# pending 停在断点等律师选择，review 待审核，generated 已生成过起诉状，failed 流程没跑完（出错或被重启打断）
CaseStatus = Literal["analyzing", "pending", "review", "generated", "failed"]


class CaseSummary(BaseModel):
    """「我的案件」列表的一项。名称以律师改过的为准；还没识别出来的为 None。"""

    run_id: str
    # unreadable：这次没读出来，不是案件本身的状态，稍后刷新再看
    status: CaseStatus | Literal["unreadable"]
    defendant_name: str | None = None
    # 工程地点：抽取字段里没有单独的项目名称，项目名写在工程地点里
    project_site: str | None = None
    first_file: str | None = None  # 第一份材料的文件名，识别不出被告时靠它认案件
    created_at: float
    expires_at: float
    changed_since_generated: bool = False
    # 分析失败、可以从中断处接着跑；失败而为 False 的只能重新上传
    can_reanalyze: bool = False
    can_supplement: bool = False  # 以下六项同 CaseState
    supplementing: bool = False
    supplement_failed: bool = False
    supplement_failure: str | None = None
    failed_contract_choice: dict[str, Any] | None = None
    generated_before_supplement: bool = False
    # 定稿状态（#452）；为空时不显示入口：功能没开，或这个案件不能交（还没生成起诉状、没有快照）
    final_draft: FinalDraft | None = None


class ContractUnclear(BaseModel):
    """材料里有几份合同、分不清哪一份是本案的。"""

    contracts: list[str]  # 各份合同的文件名
    reason: str  # 为什么分不清，如「没有一份的合同编号与审批表对得上」
    fields: list[str]  # 受影响的字段 key；律师改字段后由 /api/validate 重新给


class CaseState(BaseModel):
    """
    agent 会话状态（贯穿 analyze/resume），是 /api/analyze、/api/resume 的响应体。
    status 为 analyzing、failed 时没有可审核的内容，字段等一律为空，前端按状态转到进度页或失败说明。
    """

    run_id: str
    status: CaseStatus = "review"
    # 律师的修改（字段 key → 改后的值）与版本号：保存、生成、断点作答都提交所见的版本
    edits: dict[str, str] = {}
    version: int = 0
    generated_version: int | None = None  # 上次生成起诉状时的版本号；没生成过为 None
    expires_at: float | None = None  # 到期清除时间（秒级时间戳）
    can_reanalyze: bool = False  # 同 CaseSummary.can_reanalyze
    failure: str | None = None  # 分析失败的原因，给律师看；重启打断的、说不清原因的为 None
    # 补充材料（#598）。能不能补充材料：正在分析的、第一次分析就失败的不能
    can_supplement: bool = False
    # 正在分析补充的材料，或改选本案合同后正在重跑（#640）；分析中而为 False 的，是首次分析、重新分析或处理断点作答
    supplementing: bool = False
    # 上次补充的材料、或改选本案合同（#640）没有分析成功：案件仍是之前的样子，可以再试；原因说不清、服务重启过的，supplement_failure 为 None
    supplement_failed: bool = False
    supplement_failure: str | None = None
    # 没有成功的那次是改选本案合同：当时选的，形状同 contract_choice；案件仍按 contract_choice。补充材料没成功的为 None
    failed_contract_choice: dict[str, Any] | None = None
    # 生成过起诉状，但那是补充材料（或改选）之前的内容，要重新生成
    generated_before_supplement: bool = False
    # 「重新分析后有变化」，律师改过的排最前；停在断点时为空，一直显示到下次补充材料或改选本案合同
    supplement_changes: list[SupplementChange] = []
    extracted_fields: dict[str, Any] = {}
    validations: list[dict[str, Any]] = []
    # 分不清本案合同（#369）时给：审核页把受影响的字段合成一件事（#586）；认准了、只有一份合同的为 None
    contract_unclear: ContractUnclear | None = None
    # 当前的结果按律师的哪种选择认本案合同（#635），形状见 services/contract_choice；没问过、这次没用上的为 None
    contract_choice: dict[str, Any] | None = None
    # 改选时可选的几份合同（#640）；contract_choice 为 None 时为空
    contract_options: list[ContractOption] = []
    # 改选之前律师改过的字段（key → 当时改成的值），改选后照样保留，要核对是否适用；没改选过、之后生成过起诉状的为空
    edits_before_choice: dict[str, str] = {}
    # 不再生成（#586），固定为空：升级前打开、还没刷新的页面仍在读，缺了会白屏
    validation_report: str = ""
    highlight_list: str = ""
    readiness: int = 0
    pending: PendingDecision | None = None
    # 审核工作区（#246）的材料定位 {字段 key: MaterialLocation、缺失字段的 MissingFieldLocation、原文未找到又没有
    # 可跳页的 UnviewableLocation（#254）、冲突字段的 ConflictLocation（#255），或多份材料同等命中的 SameHitLocation、
    # 派生字段的 DerivedLocation（#256）}；
    # 没有定位的字段不出现
    material_locations: dict[
        str,
        Annotated[
            MaterialLocation
            | MissingFieldLocation
            | UnviewableLocation
            | ConflictLocation
            | SameHitLocation
            | DerivedLocation,
            Field(discriminator="reason"),
        ],
    ] = {}
    merged_materials: list[MergedMaterial] = []
