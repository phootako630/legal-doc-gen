// 共享类型定义：所有接口、枚举、联合类型均在此声明，前后端数据契约的前端侧

/** 单页文本（供抽取值回原文定位到具体页码） */
export interface PageText {
  page: number;
  text: string;
}

/** 后端返回的单个文件解析结果 */
/** 文件类型（上传页律师可改） */
export type DocType = '审批表' | '合同' | '补充协议' | '验收报告' | '战略合同' | '签证报价结算资料' | '未知';

/** 合并文件里的一段：第 start–end 页（1 起、两端都含）是一份 type 类材料 */
export interface Segment {
  start: number;
  end: number;
  type: DocType;
}

/** 律师划出的一份材料：类型与它在合并文件里的页（可以是不相连的几段，错放的页归回所属材料） */
export interface SplitPiece {
  type: DocType;
  ranges: { start: number; end: number }[];
}

/** 从合并文件拆出的材料：合并文件名，以及它的每一页是合并文件的第几页。原样带回分析接口 */
export interface MergedOrigin {
  filename: string;
  pages: number[];
}

export interface ParsedFile {
  filename: string;
  identified_type: DocType;
  detected_type?: DocType; // 系统原先识别的类型；与 identified_type 不同说明律师改过
  pleading?: '起诉状' | '仲裁申请书' | null; // 看着是律师写的文书、不是案件材料；旧数据没有
  is_handover_list?: boolean; // 标题写明是移交清单（#621），原样带回分析接口；旧数据没有
  text: string;
  is_scanned: boolean;
  page_count: number;
  pages: PageText[];
  scan_layer_pages?: PageText[]; // 扫描文字层页（#202）：按需 OCR 读不到时才退回去用
  file_id?: string | null; // 扫描件暂存字节引用，供 agent 按需 OCR；非扫描件为 null
  source_id?: string | null; // 线上案件快照（#157）存下的原件（内容 sha256）；原样带回分析接口
  upload_index?: number | null; // 是本次上传的第几个文件（0 起），据此找回浏览器里的 File
  suggested_segments?: Segment[]; // 看着像合并文件时系统建议的分段；看不出时为空
  origin?: MergedOrigin | null; // 从合并文件拆出的材料才有
  unread_note?: string | null; // 文字版材料里系统没有识别的页的提醒
}

/** POST /api/upload 的响应 */
export interface UploadResponse {
  files: ParsedFile[];
  can_proceed: boolean;
  missing_materials: string[];
  warnings: string[];
  /** 每条 warnings 说的是第几个上传的文件（同 upload_index），移除那个文件时据此去掉提示 */
  warning_indexes: number[];
  /** 同名材料自动编号的说明（#121），旧后端不返回 */
  renamed?: string[];
  /** 每条 renamed 说的是第几个上传的文件，用法同 warning_indexes */
  renamed_indexes?: number[];
}

/** GET /api/case/{run_id}/progress 的响应：分析的实时阶段。升级前发起的按请求编号查 /api/analyze/progress */
export interface LlmProgress {
  active: boolean;
  stage: '材料清点' | '字段抽取' | '校验高亮' | '';
  stage_index: number;
  total_stages: number;
  stage_elapsed_s: number;
}

/** GET /api/upload/progress 的响应：上传处理期间的实时进度（前端轮询用） */
export interface UploadProgress {
  active: boolean;
  filename: string | null;
  file_index: number;
  total_files: number;
  stage: '解析中' | 'OCR识别中' | '';
  done_pages: number;
  total_pages: number;
}

/** 字段来源通道（用于 confidence 计算与展示） */
export type SourceChannel = 'text' | 'ocr' | 'multimodal';

/** 单个字段值（AI 抽取格式；出处字段由后端逐页锚定补充，供回溯） */
export interface FieldValue {
  value: string | number | null;
  src: string;
  page?: number | null; // 值回原文命中的真实页码（未命中为 null）
  anchor?: string | null; // 原文命中片段（反幻觉比对 / 高亮）
  channel?: SourceChannel; // 命中所在文件的来源通道
  confidence?: number; // 0–100 软置信度，仅供 UI 排序/默认展开
  source_file?: string | null; // 锚定命中的实际文件（未命中为 null；#60，规则据此判断来源）
  verified?: boolean; // 值是否在原文命中
}

/** 抽取结果 JSON */
export interface ExtractedFields {
  plaintiff_branch_raw: FieldValue;
  plaintiff_name_final: FieldValue;
  plaintiff_credit_code: FieldValue;
  plaintiff_person_in_charge: FieldValue;
  plaintiff_address: FieldValue;
  plaintiff_phone: FieldValue;
  defendant_name: FieldValue;
  defendant_credit_code: FieldValue;
  defendant_legal_rep: FieldValue;
  defendant_address: FieldValue;
  contacts: { name: FieldValue; phone: FieldValue }[];
  contract_no: FieldValue;
  contract_title: FieldValue;
  contract_sign_date: FieldValue;
  elevator_qty: FieldValue;
  elevator_qty_by_approval: FieldValue;
  elevator_qty_by_contract: FieldValue;
  elevator_qty_by_acceptance: FieldValue;
  total_amount: FieldValue;
  paid_amount: FieldValue;
  unpaid_amount: FieldValue;
  claim_amount?: FieldValue; // 派生：诉请金额（质保金未到期时只诉已到期部分，#138）
  amount_currency: FieldValue;
  acceptance_latest_date: FieldValue;
  payment_clause_location: FieldValue;
  payment_clause_text: FieldValue;
  breach_interest_clause_location: FieldValue;
  breach_interest_rate_text: FieldValue;
  dispute_clause_location: FieldValue;
  dispute_clause_text: FieldValue;
  project_site: FieldValue;
  internet_lookup_status: FieldValue;
  // 派生字段（后端 derived_fields 按律师话术/工程所在地推定，律师可改）；旧会话可能没有
  interest_rate_basis?: FieldValue;
  court_district?: FieldValue;
  // 律师确认单规则引入的字段（后端抽取或派生；旧会话可能没有）
  contract_type?: FieldValue;
  payment_clause_summary?: FieldValue;
  payment_cite_location?: FieldValue; // 派生：欠款对应的付款节点条款号
  payment_cite_text?: FieldValue; // 派生：欠款对应的付款节点原文（写入起诉状）
  retention_ratio?: FieldValue;
  payable_ratio?: FieldValue;
  jurisdiction_text?: FieldValue;
  // 律师补充确认单规则引入的字段
  contract_party_b?: FieldValue;
  contract_party_a?: FieldValue; // 合同盖章页甲方 / 买方（被告名称以此为准）
  elevator_qty_contract?: FieldValue;
  elevator_qty_vge?: FieldValue;
  handover_text?: FieldValue;
  handover_clause_text?: FieldValue; // 合同约定移交对象的条款（约定移交物业才写「移交物业」）
  retention_clause_text?: FieldValue;
  retention_unpaid_amount?: FieldValue;
  document_kind?: FieldValue;
  arbitration_institution?: FieldValue;
  addressee?: FieldValue;
  // 第三轮确认单规则引入的字段
  breach_clause_text?: FieldValue; // 甲方逾期付款违约条款原文
  interest_term?: FieldValue; // 派生：违约金 / 逾期付款利息
  breach_clause_sentence?: FieldValue; // 派生：约定违约金时引用违约条款的一句
  paid_note?: FieldValue; // 派生：已付款占合同款比例
  unpaid_note?: FieldValue; // 派生：欠款占合同款比例，或（到期金额-已付）算式
  payable_amount?: FieldValue; // 派生：「支付至X%合同款¥…元」的金额（已付 + 欠款）
  debt_term?: FieldValue; // 派生：诉请写「剩余合同款」还是「到期合同款」
  warranty_expiry_sentence?: FieldValue; // 派生：欠款含质保金时「，质保期已于…到期」
  supplement_agreement?: FieldValue; // 上传材料中的补充协议文件名
  supplement_sentence?: FieldValue; // 派生：「后双方签订补充协议，确认合同总价变更为…」
  contract_total_in_contract?: FieldValue; // 合同正文约定的原合同总价
  contract_equipment_amount?: FieldValue; // 一体化合同价格表的设备款小计（#140）
  contract_install_amount?: FieldValue; // 一体化合同价格表的安装款小计（#140）
  contract_total_breakdown?: FieldValue; // 派生：「（设备款¥…元 + 安装款¥…元）」括注
  contract_total_stated?: FieldValue; // 派生：起诉状「合同总价为¥…元」（有补充协议时为原价）
  delivery_place?: FieldValue; // 买卖合同交货地点
  install_address?: FieldValue; // 验收报告安装地点（推断管辖用）
  penalty_amount?: FieldValue; // 派生：违约金金额（一次性；或按日计付的暂计金额）
  penalty_daily_text?: FieldValue; // 派生：按日计付标准「每日N元」
  penalty_start_date?: FieldValue; // 派生：按日违约金起算日（付款期限届满次日）
  penalty_until_date?: FieldValue; // 派生：暂计至（起诉状生成当日）
  warranty_period?: FieldValue; // 合同质保期（如「二年」）
  contract_sign_place?: FieldValue; // 合同盖章页「合同签订地」（约定签订地法院时推断管辖）
  contract_sign_place_cover?: FieldValue; // 合同封面「合同订立地点」（与盖章页不一致时交律师）
  defendant_address_ref?: FieldValue; // 审批表买方地址 / 合同甲方地址等非工商登记地址（仅供律师参考，不推断法院，确认单（九）第 2 题）
  penalty_cap?: FieldValue; // 派生：违约金 / 利息上限「，最高不超过……」
}

/** 交叉校验单项结果（②：由后端确定性代码判定，非 LLM） */
export interface ValidationCheck {
  key: string; // 'amount_reconcile' | 'qty_consistency' | 'credit_code' | 'date_valid' | 'materials' | ...
  passed: boolean;
  applicable: boolean; // false 表示输入不足、本次跳过（既非通过也非冲突）
  is_conflict: boolean; // applicable 且未通过 = 真冲突
  needs_review?: boolean; // 通过但需律师留意（如台数不一致已按规则取验收报告口径）
  message: string; // 中文说明
  related_fields: string[];
}

/** agent 命中的待决断点（interrupt）——审核页据此渲染让律师决定 */
export interface PendingDecision {
  kind: 'missing' | 'conflict' | 'confirm' | 'contract';
  question: string; // 中文，问律师
  options: string[]; // 冲突时的候选值（可空，律师可自由编辑）
  /** options 里的值选了是什么意思，如 90% → 不含质保金（旧会话可能没有） */
  option_notes?: Record<string, string>;
  field_keys: string[]; // 涉及的字段 key
  /** 冲突断点：各字段的候选值及来源（旧会话可能没有） */
  field_options?: Record<string, FieldOption[]>;
  /** 补充材料（或改选本案合同）后重新问的：律师之前定的值（字段 key → 值），空串是当时留空；第一次问的没有 */
  previous_values?: Record<string, string>;
  /** kind 为 contract 时可选的几份合同（#635）；旧会话没有 */
  contracts?: ContractOption[];
}

/** 「本案是哪份合同」断点里可选的一份合同；同一案件里文件名不重复，回答时用文件名指代 */
export interface ContractOption {
  filename: string;
  is_scanned: boolean;
  page_count: number;
}

/** 律师对「本案是哪份合同」的选择：contract 是只诉的那份或主合同；合并起诉、不确定的只有 choice */
export interface ContractAnswer {
  choice: 'single' | 'main_orders' | 'merge' | 'unsure';
  contract?: string;
  orders?: string[];
}

/** 断点作答：字段 key → 取值，留空为 null；选本案合同的取值是一个对象 */
export type Decisions = Record<string, string | ContractAnswer | null>;

/** 冲突字段的一个候选值：value 可直接回填，source 说明出处或算法 */
export interface FieldOption {
  value: string;
  source: string;
  /**
   * 结构化来源（#255）：值取自哪些抽取字段，材料面板按冲突字段材料定位里同名的来源显示；推算值为空列表。
   * 升级前的会话（checkpoint 里没有）为 null 或不返回，材料面板退回显示 source 文字
   */
  source_fields?: string[] | null;
}

/** 案件状态：分析中（含处理断点作答）/ 停在断点等律师选择 / 待核对 / 已生成过起诉状 / 分析失败 */
export type CaseStatus = 'analyzing' | 'pending' | 'review' | 'generated' | 'failed';

/** 定稿状态（#452）；outdated 是交上（或标记未修改）之后又重新生成过起诉状 */
export interface FinalDraft {
  status: 'none' | 'unmodified' | 'uploaded' | 'outdated';
  /** 什么时候交上、标记的 */
  at: number | null;
}

/** 已到期、还没交定稿的案件（#453）；案件内容已清除，只有这几项。名称没识别出来的为空串 */
export interface ExpiredCase {
  run_id: string;
  defendant: string;
  /** 工程地点 */
  project_site: string;
  /** 第一次生成起诉状的时间；没记上的为 null */
  generated_at: number | null;
}

/** GET /api/final-drafts/pending */
export interface PendingDraftList {
  cases: ExpiredCase[];
  /** false：本人有到期案件暂时读不出来，没有列全 */
  complete: boolean;
}

/** 补充材料（#598）、改选本案合同（#640）的情况，案件和列表里都有；旧后端不返回 */
export interface SupplementState {
  /** 能不能补充材料：正在分析的、第一次分析就失败的不能 */
  can_supplement?: boolean;
  /** 正在分析补充的材料，或改选本案合同后正在重新分析；分析中而为 false 的，是首次分析、重新分析或处理断点作答 */
  supplementing?: boolean;
  /** 上次补充的材料、或改选本案合同没有分析成功，案件仍是之前的样子 */
  supplement_failed?: boolean;
  /** 没成功的原因；说不清、服务重启过的为 null */
  supplement_failure?: string | null;
  /** 没成功的是改选本案合同（#640）时：当时选的，案件仍按原来的；补充材料没成功的为 null。旧后端不返回 */
  failed_contract_choice?: ContractAnswer | null;
  /** 起诉状是补充材料（或改选）之前生成的，要重新生成 */
  generated_before_supplement?: boolean;
}

/** 重新分析（补充材料、改选本案合同）后系统读出的值变了的一栏；没有读到的为 null */
export interface SupplementChange {
  key: string;
  old: string | null;
  new: string | null;
  /** 律师改过的值；没改过为 null，空串是律师清空过 */
  lawyer_value: string | null;
}

/** 补充页列出的一份已有材料 */
export interface CaseMaterial {
  /** 提交时用的编号 */
  id: string;
  filename: string;
  identified_type: DocType;
  detected_type: DocType | null;
  /** 标题写明是移交清单；认移交清单之前发起的案件为 false */
  is_handover_list: boolean;
  is_scanned: boolean;
  page_count: number;
  origin: MergedOrigin | null;
  /** false：上次没有分析成功的那次加的 */
  in_case: boolean;
  /** 默认是否保留：上次没有分析成功的那次去掉的为 false */
  included: boolean;
}

/** GET /api/case/{run_id}/materials */
export interface CaseMaterials {
  version: number;
  expires_at: number;
  materials: CaseMaterial[];
}

/** 「我的案件」列表的一项（GET /api/cases）；名称以律师改过的为准，还没识别出来的为 null */
export interface CaseSummary extends SupplementState {
  run_id: string;
  /** unreadable：这次没读出来，不是案件本身的状态，稍后刷新再看 */
  status: CaseStatus | 'unreadable';
  defendant_name: string | null;
  /** 工程地点：没有单独的项目名称字段，项目名写在工程地点里 */
  project_site: string | null;
  first_file: string | null;
  created_at: number;
  expires_at: number;
  changed_since_generated: boolean;
  /** 分析失败、可以从中断处重新分析；失败而为 false 的只能重新上传 */
  can_reanalyze: boolean;
  /** 定稿状态；为空时不显示入口（功能没开，或这个案件不能交） */
  final_draft?: FinalDraft | null;
}

/**
 * agent 会话状态：GET /api/case/{run_id}、POST /api/resume 的响应体；升级前发起的由 /api/analyze/result 取回。
 * run_id 供 resume 定位会话、
 * readiness（起诉状就绪度 0–100）、pending（断点，null 表示无待决）。
 */
export interface CaseState extends SupplementState {
  run_id: string;
  /** analyzing、failed 时没有可审核的内容，下面的字段等都是空的 */
  status: CaseStatus;
  /** 律师的修改（字段 key → 改后的值）与版本号：保存、生成、断点作答都提交所见的版本 */
  edits: Record<string, string>;
  version: number;
  /** 上次生成起诉状时的版本号；没生成过为 null */
  generated_version: number | null;
  /** 到期清除时间（秒级时间戳） */
  expires_at: number;
  /** 同 CaseSummary.can_reanalyze */
  can_reanalyze: boolean;
  /** 分析失败的原因；服务重启打断的、说不清原因的为 null */
  failure: string | null;
  /** 「重新分析后有变化」，律师改过的在前；停在断点时为空。可能有审核页不显示的字段 */
  supplement_changes?: SupplementChange[];
  extracted_fields: ExtractedFields;
  validations: ValidationCheck[];
  /** 分不清本案合同：是哪几份、为什么、影响哪些字段（字段 key）；认准了、只有一份合同的为 null。旧后端不返回 */
  contract_unclear?: { contracts: string[]; reason: string; fields: string[] } | null;
  /** 当前的结果按律师的哪种选择认本案合同；没问过、这次没用上的为 null。旧后端不返回 */
  contract_choice?: ContractAnswer | null;
  /** 改选时可选的几份合同（#640）；没有可改选的为空 */
  contract_options?: ContractOption[];
  /** 改选之前律师改过的字段（字段 key → 值），改选后照样保留，要核对；没改选过、之后生成过起诉状的为空 */
  edits_before_choice?: Record<string, string>;
  readiness: number;
  pending: PendingDecision | null;
  /**
   * 审核工作区（#246）的材料定位 {字段 key: 定位}，缺失字段为读过 / 没读过的页，原文未找到又没有可跳页的为原因
   * （#254），冲突字段按来源列出（#255），多份材料同等命中的列出各份候选材料、派生字段只给 reason（#256）；
   * 没有定位的字段不出现；
   * 旧后端时不返回
   */
  material_locations?: Record<
    string,
    | MaterialLocation
    | MissingFieldLocation
    | UnviewableLocation
    | ConflictLocation
    | SameHitLocation
    | DerivedLocation
  >;
  /** 从合并文件拆出的材料：审核页在「材料第 N 页」旁注明是合并文件的第几页；旧后端不返回 */
  merged_materials?: MergedMaterial[];
}

/** 从合并文件拆出的一份材料（后端 MergedMaterial） */
export interface MergedMaterial {
  name: string;
  material: string | null; // 不透明材料引用；材料面板打不开时为 null
  merged_name: string;
  pages: number[]; // 每一页是合并文件的第几页
}

/**
 * 材料定位依据（后端 MaterialLocation.reason，口径同 build-review-fields 的 inferStatus）：normal「正常」、
 * ocr_uncertain「待核实」（OCR 识别），值都在定位页命中；not_found「待核实」（原文未找到，#254），定位页是模型
 * 出处写的页。缺失字段见 MissingFieldLocation
 */
export type MaterialLocationReason = 'normal' | 'ocr_uncertain' | 'not_found';

/**
 * 材料页上的一个高亮框（#252，后端 HighlightBox）：PDF 用户空间坐标，单位 pt，原点在页面左下角、y 向上，
 * 不随页面旋转变（同 PDF 的 /Rect）
 */
export interface HighlightBox {
  x0: number;
  y0: number;
  x1: number;
  y1: number;
}

/** 审核字段的材料定位（#246）：材料面板跳到哪份上传材料的第几页 */
export interface MaterialLocation {
  /** 会话内的不透明材料引用（材料下载接口用）；不含文件名 */
  material: string;
  /** 材料第 N 页（1 起） */
  page: number;
  /**
   * 定位依据，与审核页显示的状态一致：normal 显示「正常」；ocr_uncertain 显示「待核实」（扫描件出处补标了
   * 「OCR识别，请核实」）；not_found 显示「待核实」（原文未找到，这一页是模型出处写的页，#254）。
   * 冲突见 ConflictLocation，派生见 #256
   */
  reason: MaterialLocationReason;
  /**
   * 命中位置的高亮框（#252）：出处页是文字页、后端在文字层里逐字搜得到坐标时给，跨行时每行一个；这一页命中
   * 多处时每处都框出，按在文字里的先后排列。扫描页、等价命中、搜不中的、原文未找到的为空，只跳页。
   * 旧后端不返回该字段
   */
  boxes?: HighlightBox[];
  /** 画上框的命中处数（#256）；大于 1 时材料面板说明「本页有 N 处相同文字」。旧后端不返回 */
  hits?: number;
  /** 值在这一页命中却没画框的原因（#256）；画了框、原文未找到等为 null。旧后端不返回 */
  no_box?: NoBoxReason | null;
  /**
   * 出处是 Word 时给（#247，后端 WordText）：material 是 Word 的引用，page 固定为 1，材料面板显示系统解析出的文字；
   * PDF 的定位不给
   */
  word?: WordTextLocation;
}

/** Word 解析文字里的一段 [start, end)（#247，后端 WordTextRange），按 UTF-16 下标（JavaScript 字符串下标） */
export interface WordTextRange {
  start: number;
  end: number;
}

/** 出处是 Word 的定位（#247，后端 WordText）：只标与字段值逐字相同的文字（口径见后端 services/word_material） */
export interface WordTextLocation {
  /** 字段值在文字里的位置（锚定取的那一处）；不标时为 null */
  mark: WordTextRange | null;
  /** 文中另有几处相同文字 */
  others: number;
  /** 值命中却不标的原因：equivalent 原文写法不同（等价命中）；not_located 未能标出位置；其余为 null */
  unmarked: 'equivalent' | 'not_located' | null;
}

/**
 * 没画框的原因（#256，后端 NoBoxReason）：equivalent 原文写法与左侧内容不同（金额、日期、台数、条款号按等价命中）；
 * no_coords 文字页上没找到坐标；scanned 扫描页
 */
export type NoBoxReason = 'equivalent' | 'no_coords' | 'scanned';

/** 多份材料同等命中的字段的一份候选材料（#256，后端 SameHitMaterial），画框口径同 MaterialLocation */
export interface SameHitMaterial {
  /** 上传材料的文件名，小标签上显示 */
  name: string;
  /**
   * 模型原本在出处里写的那份（排第一）。出处被锚定改写过时它可能不是出处现在写的那份（补读后才命中、出处没改回，
   * PR #434 维护者决定），这时另带 cited_at_extraction。模型写的文件不在候选里、出处没写文件（#354）时都为 false
   */
  chosen: boolean;
  /** chosen 的那份不是出处现在写的那份时为 true：标「最初所写」，不标「系统所选」；其余候选、旧后端不给 */
  cited_at_extraction?: boolean;
  /** 会话内的不透明材料引用；材料面板打不开的材料（暂存开关关闭时的文字版 PDF 等）为 null，只列名字 */
  material: string | null;
  page: number | null;
  boxes: HighlightBox[];
  hits: number;
  no_box: NoBoxReason | null;
  /** 这份是 Word 时给（#247）：material 是 Word 的引用，材料面板显示解析文字；其余材料不给 */
  word?: WordTextLocation;
}

/**
 * 值同等质量地命中几份上传材料的字段（#256，后端 SameHitLocation）：选哪份不是原文核实出来的。模型原本写的那份在候选里
 * 时排第一（chosen）：出处现在写的就是它时标「系统所选」，出处被改写成别的那份时标「最初所写」（cited_at_extraction）；
 * 其余按上传顺序。一份都没标 chosen 时全部按上传顺序（#354）
 */
export interface SameHitLocation {
  reason: 'same_hit';
  candidates: SameHitMaterial[];
  /**
   * 派生字段沿用的上游字段同等命中时给（#354）：候选是上游字段的。沿用上游出处的只有按规则推出的派生字段，
   * 只会是 rule（后端 SameHitLocation.source）；上游字段自己、旧后端不给
   */
  source?: Extract<DerivedSource, 'rule'>;
}

/**
 * 派生字段的值从哪来（后端 DerivedSource，PR #314 维护者决定第 1 点）：rule 按律师确认的规则推出；plaintiff_table
 * 取自《原告信息表》；lawyer_fixed 律师给定的固定值（原告电话）
 */
export type DerivedSource = 'rule' | 'plaintiff_table' | 'lawyer_fixed';

/**
 * 派生字段（#256，后端 DerivedLocation）：按值从哪来说明。出处沿用了上游字段的材料与页码时带 material、page，
 * 材料面板跳到这一页并提示值是推出来的、只跳页不画框；没有时不跳页，提示在预览页核对（系统没有填值的，提示看来源）
 */
export interface DerivedLocation {
  reason: 'derived';
  /** 旧后端不返回，按 rule 处理 */
  source?: DerivedSource;
  /**
   * 出处沿用的上游材料（同 MaterialLocation.material）：被告名称、原告名称等「以合同为准」的值，出处写的材料能在
   * 材料面板查看、页码与出处一致时才给，与 page 同时出现；旧后端、没有出处页的派生字段不给
   */
  material?: string;
  /** 出处写的材料第 N 页（1 起），与 material 同时出现 */
  page?: number;
  /**
   * 出处只写「签章页」「封面」等、没写页码时为 true：page 是上游值在材料中出现的页（后端锚定命中），不一定是出处
   * 所说的位置。只与 material、page 一起出现；出处写了页码、旧后端都不给
   */
  page_from_anchor?: true;
}

/** 一份上传材料系统读过 / 没读过的页（#254，后端 MaterialReads） */
export interface MaterialReads {
  /** 上传材料的文件名 */
  name: string;
  /** 会话内的不透明材料引用；材料面板打不开的材料（暂存开关关闭时的文字版 PDF）为 null，只列页、不能跳 */
  material: string | null;
  /** 读过的页码，升序 */
  read: number[];
  /** 没读过的页码，升序（页数上限没识别、退回去用的扫描文字层页等） */
  unread: number[];
  /** Word（#247）为 true：material 是 Word 的引用，材料面板显示解析出的文字；其余材料不给 */
  word?: true;
}

/** 缺失字段的材料定位（#254，后端 MissingFieldLocation）：没有页可跳，列出每份上传材料读过 / 没读过的页 */
export interface MissingFieldLocation {
  reason: 'missing';
  materials: MaterialReads[];
}

/**
 * 原文未找到、又没有可跳页的字段（#254，后端 UnviewableLocation）：cannot_open 出处写的材料在本案里、但材料面板
 * 打不开；no_page 出处没写页码、页码超出页数或写的材料对不上本案材料
 */
export interface UnviewableLocation {
  reason: 'not_found_unviewable';
  cause: 'no_page' | 'cannot_open';
}

/**
 * 冲突字段的一个来源（#255，后端 ConflictSource）：材料面板的一个小标签。能跳页的带材料、页码（口径同
 * MaterialLocation），定不到页的只有字段 key，面板显示该字段的出处文字
 */
export interface ConflictSource {
  /** 来源字段 key；断点候选的 source_fields 按它对上 */
  field: string;
  /** 上传材料的文件名，小标签上显示；定不到页时为 null */
  name: string | null;
  material: string | null;
  page: number | null;
  reason: MaterialLocationReason | null;
  boxes?: HighlightBox[];
  /** 来源是 Word 时给（#247）：标签切换后显示 Word 解析文字；其余来源不给 */
  word?: WordTextLocation;
}

/** 冲突字段的材料定位（#255，后端 ConflictLocation）：按来源分小标签，律师逐个切换查看 */
export interface ConflictLocation {
  reason: 'conflict';
  sources: ConflictSource[];
}

/** 起诉状段落类型（后端 complaint_layout.ParagraphKind）：只在后端判断，这里不再逐行猜 */
export type ParagraphKind =
  | 'title'
  | 'party'
  | 'party_detail'
  | 'heading'
  | 'claim'
  | 'body'
  | 'salutation'
  | 'addressee'
  | 'signature'
  | 'date'
  | 'blank';

/** 起诉状的一段；text 带填空标记 ⟦…⟧ 与缺失 / 冲突 / 待核实标记，和全文相同 */
export interface ComplaintParagraph {
  kind: ParagraphKind;
  text: string;
}

/** POST /api/generate 的响应 */
export interface GenerateResponse {
  complaint_text: string;
  paragraphs: ComplaintParagraph[];
  /** Word 文件内容（base64）；后端还是旧版本时没有 */
  docx_base64?: string;
  /** 正文里写着【待补充】的字段（#422）；后端还是旧版本时没有 */
  missing_fields?: MissingField[];
}

/** 正文里写着【待补充】的一个字段；src 是后端写的出处（为什么留空），没写时为空串 */
export interface MissingField {
  key: string;
  src: string;
}

/** 生成好的起诉状：预览的全文和要下载的 Word 文件是同一次生成的 */
export interface GeneratedComplaint {
  /** 全文，含填空标记与审核提示（【待补充】、【高亮冲突：…】、⚠️ 待核实：…）：数提醒有几处、取文件名用 */
  text: string;
  /** 全文按段拆开，预览据此排版 */
  paragraphs: ComplaintParagraph[];
  docx: Blob;
  /** 【待补充】分别是哪些字段：只在提醒面板列出；旧后端没有 */
  missingFields?: MissingField[];
}

/** 律师在审核页改过的字段在分析结果里的原样（字段 key → 整个字段）：重算时带给后端，推它们的来源（#541） */
export type EditedOriginals = Record<string, FieldValue>;

/** POST /api/validate 的响应：审核页改字段后重算的确定性校验结论（#216），格式同 CaseState.validations */
export interface ValidateResponse {
  validations: ValidationCheck[];
  /** 系统按律师的修改重新推出、与提交时不同的字段（#422）；没有律师改过的字段。旧后端不返回 */
  refreshed_fields?: Record<string, FieldValue>;
  /** 上面这些字段的材料定位；判为冲突的不给。旧后端不返回 */
  refreshed_locations?: CaseState['material_locations'];
  /**
   * 律师改过的字段，假如没改这一项、系统按律师其他的修改会推出什么（#541）；与分析时一样的没有。
   * 只用来显示来源：里面的值不是律师改的那个，不能当成当前的值提交。旧后端不返回
   */
  edited_refreshed_fields?: Record<string, FieldValue>;
  /** 上面这些字段的材料定位；判为冲突的不给。旧后端不返回 */
  edited_refreshed_locations?: CaseState['material_locations'];
  /** 仍受「分不清本案合同」影响的字段，换掉 CaseState.contract_unclear.fields。旧后端不返回 */
  contract_unclear_fields?: string[];
}

/** 字段在审核表格中的状态 */
export type FieldStatus = 'normal' | 'missing' | 'conflict' | 'ocr_uncertain';

/** 审核表格中的单行 */
export interface ReviewField {
  key: string;
  label: string;
  value: string | null;
  src: string; // 出处原文，归组、判断都用它；显示时经 sourceText 换掉英文字段名
  page?: number | null; // 值回原文命中的真实页码（供来源列展示，未命中为 null）
  source_file?: string | null; // 命中所在的材料文件名（未命中、几份同等命中时为 null）
  channel?: SourceChannel; // 命中所在文件的来源通道
  status: FieldStatus;
  isEditing: boolean;
  editedValue?: string;
}

/** 流程步骤 */
export type FlowStep = 'upload' | 'processing' | 'review' | 'preview';

/** 处理子步骤 */
export type ProcessingSubStep = 'parsing' | 'extracting' | 'validating';

/** 原告信息表的一行（总公司 / 分公司 / 子公司） */
export interface BranchEntry {
  name: string;
  credit_code: string;
  address: string;
  representative: string; // 法定代表人或负责人
  phone: string;
}

/** GET /api/branches：当前生效的原告信息表 */
export interface BranchTable {
  entries: BranchEntry[];
  updated_at: string | null;
  source_file: string | null;
  uploaded_by?: string | null; // 上传人姓名（没补姓名的老账号是原账号名；本地开发为空）
  age_days: number | null;
  stale: boolean; // 从未上传或超过 stale_days 天未更新
  stale_days: number;
  warnings: string[];
}

/** 上传预览中相对当前版本的一处变更 */
export interface BranchDiffItem {
  name: string;
  kind: 'added' | 'removed' | 'changed';
  changes: { field: string; label: string; old: string; new: string }[];
}

/** POST /api/branches/preview：解析结果 + 校验问题 + 变更（尚未保存） */
export interface BranchPreview {
  source_file: string;
  entries: BranchEntry[];
  errors: string[];
  warnings: string[];
  diff: BranchDiffItem[];
}

/** 原告信息表的历史版本 */
export interface BranchHistoryItem {
  id: string;
  updated_at: string | null;
  source_file: string | null;
  uploaded_by?: string | null;
  count: number;
}

/** 律师反馈的问题分类（固定枚举：后端只把分类与字段 key 写进运行日志，不写说明文字） */
export type FeedbackCategory = 'wrong_value' | 'missing' | 'wrong_source' | 'other';

/** POST /api/feedback 的请求体 */
export interface FeedbackRequest {
  run_id: string;
  field_key: string | null; // 针对的字段；null 表示整体反馈
  category: FeedbackCategory;
  comment: string | null; // 可选文字说明（可能含案件内容，后端随案件数据保存、到期删除）
}
