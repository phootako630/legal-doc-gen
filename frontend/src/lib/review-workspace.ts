// 审核工作区视图模型（#246，规格 #251「审核工作区视图模型」）：纯函数，输入案件状态、律师修改、当前选中字段，
// 输出材料面板要显示的内容。界面组件只按它的输出渲染，不自己判断显示哪份材料、哪一页。
import { applyEditMap, buildReviewFields, isMissingValue } from './build-review-fields';
import { fieldNameMap } from './field-map';
import type { RefreshedFields } from './live-validations';
import { sourceText } from './source-text';
import type {
  CaseState,
  ConflictSource,
  DerivedSource,
  ExtractedFields,
  FieldOption,
  FieldStatus,
  HighlightBox,
  NoBoxReason,
  PendingDecision,
  SameHitMaterial,
  ValidationCheck,
} from './types';
import { wordPageView, wordTextUrl, wordTextView, type WordTextView } from './word-material';

/**
 * 视图模型用到的案件状态；extracted_fields 给冲突来源定不到页时显示出处文字（#255），没有时写「来源未注明」；
 * 也用来看跳页的派生字段值是不是空的（换一条提示）
 */
export type WorkspaceCase = Pick<CaseState, 'run_id' | 'material_locations'> &
  Partial<Pick<CaseState, 'extracted_fields'>>;

/**
 * 审核页当前显示的案件（#422）：分析结果里换进系统按律师的修改重新推出的字段与它们的材料定位，字段表和材料面板都按它
 * 显示。整个字段一起换，旧值的页码、来源文件不留在新值上。律师改过的字段也换（edited_*，#541），来源按律师其他的
 * 修改推出；它的值仍显示律师改的，由各处按 edits 取。只用来显示——自动保存、重算、生成起诉状仍用分析结果加
 * 律师修改，重新推出的值不会当成律师的修改提交
 */
export function refreshedCase(
  caseState: CaseState,
  refreshed: RefreshedFields | undefined,
): CaseState {
  const fields = { ...refreshed?.refreshed_fields, ...refreshed?.edited_refreshed_fields };
  const moved = { ...refreshed?.refreshed_locations, ...refreshed?.edited_refreshed_locations };
  const keys = Object.keys(fields);
  if (keys.length === 0) return caseState;
  const locations = { ...caseState.material_locations };
  for (const key of keys) {
    const next = moved[key];
    if (next) locations[key] = next;
    // 没有新定位：判为冲突的仍按分析时的来源列表显示，其余的旧定位指着旧值的页，去掉
    else if (locations[key]?.reason !== 'conflict') delete locations[key];
  }
  return {
    ...caseState,
    extracted_fields: { ...caseState.extracted_fields, ...fields },
    material_locations: locations,
  };
}

export interface WorkspaceInput {
  caseState: WorkspaceCase;
  /** 律师修改（字段 key → 值）：材料面板仍显示系统给的位置，顶部标注「已修改为 ××」（#256） */
  edits: Record<string, string>;
  selectedKey: string | null;
}

/** 材料面板显示的内容：上传材料的某一页 */
export interface MaterialPageView {
  kind: 'page';
  fieldKey: string;
  /** 材料下载接口地址：只含会话编号与不透明材料引用，不含文件名 */
  materialUrl: string;
  page: number;
  /**
   * 这一页上命中位置的高亮框（#252，PDF 坐标，跨行时每行一个；命中多处时每处都有框，按在文字里的先后排列，
   * 互不相连）；没有框（扫描页、等价命中、后端坐标搜不中）时不给，
   * 材料面板只跳页。框只由后端按锚定结果在文字层里搜出，前端不用 PDF.js 自己搜文字补框：两边提取文字的方式
   * 不同，搜到的位置会和后端锚定结果对不上
   */
  boxes?: HighlightBox[];
  /**
   * 材料页上方的醒目提示：原文未找到的待核实字段（这一页没有找到这个值，#254）；派生字段跳到出处页（值是推出来的，
   * 不一定在这一页原样出现）。没有时不给
   */
  notice?: string;
  /**
   * Word 材料（#247）：显示系统读出的文字，不是 PDF 页；这时 materialUrl 是取 Word 文字的地址、page 为 1、
   * 不给 boxes。提示（notice）照常显示在文字上方
   */
  word?: WordTextView;
  /**
   * 材料页上方的说明（#256）：律师修改后「已修改为 ××」、画框说明（同页多处、写法不同、没找到坐标、扫描页）。
   * 由材料面板的提示层显示，不进页面渲染；没有时不给
   */
  notes?: string[];
}

/** 缺失字段列出的一份上传材料（#254）：读过 / 没读过的页，能在面板查看的给下载地址，律师点页码跳过去 */
export interface MissingMaterialView {
  name: string;
  /** 材料下载接口地址（Word 为取文字的地址）；面板打不开的材料（暂存开关关闭时的文字版 PDF）不给，只列页 */
  materialUrl?: string;
  read: number[];
  unread: number[];
  /** Word（#247）：点页码时显示系统读出的文字 */
  word?: true;
  /** 名字旁的标注：面板打不开的材料标「无法在线打开」（PR #299 维护者决定第 1 点）；能打开的不给 */
  tag?: string;
}

/** 缺失字段的材料面板（#254）：没有页可跳，提示系统未找到，列出每份上传材料读过 / 没读过的页 */
export interface MaterialMissingView {
  kind: 'missing';
  fieldKey: string;
  message: string;
  materials: MissingMaterialView[];
  /** 律师修改后「已修改为 ××」（#256）；没有时不给 */
  notes?: string[];
}

/** 材料面板不显示材料页，只显示提示文字 */
export interface MaterialEmptyView {
  kind: 'empty';
  /** 选中的字段（面板顶部据此注明当前字段）；还没选中字段、断点还没点候选值时不给 */
  fieldKey?: string;
  message: string;
  /** 律师修改后「已修改为 ××」（#256）；没有时不给 */
  notes?: string[];
}

/** 冲突字段的一个来源小标签（#255）：能跳页的显示那一页，定不到页的显示出处文字 */
export interface ConflictSourceTab {
  /** 来源字段 key；候选没有结构化来源（升级前的会话、推算值）时为 null */
  sourceField: string | null;
  /** 小标签文字：「材料名 第 N 页」，定不到页时为来源字段的中文名 */
  label: string;
  page?: MaterialPageView;
  text?: string;
}

/** 冲突字段的材料面板（#255）：按来源分小标签，律师逐个切换；断点选择时显示某个候选值的来源 */
export interface MaterialConflictView {
  kind: 'conflict';
  fieldKey: string;
  message: string;
  tabs: ConflictSourceTab[];
  /** 打开时选中的小标签；律师切换小标签由面板自己记 */
  active: number;
  /** 律师修改后「已修改为 ××」（#256）；没有时不给 */
  notes?: string[];
}

/** 多份材料同等命中的一份候选材料的小标签（#256）：能查看的显示命中页，打不开的显示原因 */
export interface SameHitTab {
  /** 「材料名 第 N 页」，后端标了 chosen 的那份加「（系统所选）」 */
  label: string;
  page?: MaterialPageView;
  text?: string;
}

/** 多份材料同等命中的字段（#256）：顶部说明系统所选的来源不是原文核实出来的，律师逐份切换查看 */
export interface MaterialSameHitView {
  kind: 'same_hit';
  fieldKey: string;
  message: string;
  tabs: SameHitTab[];
  /** 律师修改后「已修改为 ××」；没有时不给 */
  notes?: string[];
}

export type MaterialPanelView =
  | MaterialPageView
  | MaterialMissingView
  | MaterialEmptyView
  | MaterialConflictView
  | MaterialSameHitView;

/** 没有定位的字段（暂存开关关闭时的文字版 PDF 等）显示的提示 */
export const NO_MATERIAL_PAGE = '暂无可查看的材料页';

/** 缺失字段的提示（#243 决定的用词） */
export const FIELD_NOT_FOUND = '系统没有找到这一项';

/** 原文未找到的待核实字段跳到模型出处写的页时，材料页上方的提示（#243 决定的用词） */
export const VALUE_NOT_ON_PAGE = '系统在这一页没有找到这个值，请核对';

/** 原文未找到、出处没写页码或页码对不上材料时的提示（PR #299 维护者决定第 3 点） */
export const CITED_PAGE_UNAVAILABLE = '系统注明的来源没有可查看的页，请在材料中自行核对';

/** 原文未找到、出处写的材料在材料面板打不开时的提示（PR #299 维护者决定第 3 点） */
export const MATERIAL_CANNOT_OPEN = '这份材料无法在线打开';

/** 缺失字段的材料列表里，打不开的材料名字旁的标注（PR #299 维护者决定第 1 点） */
export const CANNOT_OPEN_TAG = '无法在线打开';

/** 审核页冲突字段的材料面板顶部提示（#255） */
export const CONFLICT_SOURCES = '几处来源不一致，点下方标签逐个查看来源';

/** 审核页冲突字段只有一个来源时的顶部提示（PR #310 维护者决定第 3 点） */
export const SINGLE_SOURCE = '这个值与其他来源不一致，下方是它自己的来源';

/** 断点选择时，律师点了某个候选值：材料面板顶部提示（#255） */
export const CANDIDATE_SOURCES = '这个候选值的来源';

/** 候选值没有结构化来源（升级前的会话）或不是从材料里读的（推算值）时的提示：只显示出处文字（#255） */
export const CANDIDATE_TEXT_ONLY = '这个候选值没有可查看的材料页，来源说明如下';

/** 冲突来源定不到页时，出处文字前的说明（#255） */
export const SOURCE_WITHOUT_PAGE = '没有可查看的材料页，来源为：';

/** 断点选择时还没点候选值的提示（#255） */
export const PICK_A_CANDIDATE = '点击左侧候选值，这里显示它的来源';

/** 派生字段没有出处页、系统填了值时的提示（#256，按值从哪来分开写，PR #314 维护者决定第 1 点）：不跳页 */
export const DERIVED_NOTES: Record<DerivedSource, string> = {
  rule: '按律师确认的规则推出，请在预览页核对',
  plaintiff_table: '这一项取自原告信息表，不在案件材料里，请在预览页核对',
  lawyer_fixed: '这一项是律师给定的固定号码，不在案件材料里，请在预览页核对',
};

/**
 * 派生字段没有出处页、系统也没有填值时的提示（#581），不分值从哪来。推不出的和按规则不写的（如已付款比例）都走这里，
 * 所以只说没有填写；原因写在标题条的来源说明里（panelFieldSource），空值的来源由后端派生规则写明
 */
export const DERIVED_BLANK_NOTE = '系统没有填写这一项，原因见上方来源';

/**
 * 派生字段跳到出处页时，材料页上方的提示（按值从哪来分开写）：值是推出来的，不一定在这一页原样出现，免得律师在
 * 这一页里来回找这个值。目前带出处页的只有按规则推出的（被告名称、原告名称等「以合同为准」），另两种也写好以防
 * 后端以后给页
 */
export const DERIVED_PAGE_NOTICES: Record<DerivedSource, string> = {
  rule: '这一项按律师确认的规则推出，不是原样摘录；下方是它依据的材料页，写法可能不同，请对照核对',
  plaintiff_table: '这一项取自原告信息表，不是原样摘录；下方是来源注明的材料页，写法可能不同，请对照核对',
  lawyer_fixed: '这一项是律师给定的固定号码，不是原样摘录；下方是来源注明的材料页，写法可能不同，请对照核对',
};

/**
 * 派生字段沿用的上游字段同等命中几份材料（#354，后端 same_hit 带 source）：列出上游的候选材料，材料页上方注明值是推出来的，
 * 写法可能与候选里命中的原文不同。沿用上游出处的只有按规则推出的（后端 SameHitLocation.source 只会是 rule），
 * 原告信息表、律师固定号码类不沿用上游出处，所以只有这一句
 */
export const DERIVED_SAME_HIT_NOTE =
  '这一项按律师确认的规则推出，不是原样摘录；下方是它依据的内容同样命中的几份材料，写法可能不同，请对照核对';

/**
 * 派生字段的出处没写页码（只写「签章页」「第十二条」等，后端 page_from_anchor）：跳到的是上游字段回原文锚定命中的页
 * ——名称类（以合同甲 / 乙方为准）出处写签章页时取有盖章字样的命中页、都没有取命中的最后一页（#353），仍不保证
 * 就是出处说的盖章页；逾期利息计算标准等沿用
 * 违约条款出处的，是条款原文所在页，不是这个值出现的页。两种都不能说成「它依据的材料页」或「该值出现的页」，
 * 只说是系统找到的相关原文所在页，请律师对照核对。前半句按值从哪来分开写，同 DERIVED_PAGE_NOTICES 注明「不是原样
 * 摘录」，免得律师在这一页找这个值（如计算标准「一年期LPR…」不在条款页上）；后半句共用
 */
const ANCHORED_PAGE_TAIL = '来源没写页码，下方是系统在材料中找到的相关原文所在页，请对照核对';

export const DERIVED_ANCHORED_PAGE_NOTICES: Record<DerivedSource, string> = {
  rule: `这一项按律师确认的规则推出，不是原样摘录；${ANCHORED_PAGE_TAIL}`,
  plaintiff_table: `这一项取自原告信息表，不是原样摘录；${ANCHORED_PAGE_TAIL}`,
  lawyer_fixed: `这一项是律师给定的固定号码，不是原样摘录；${ANCHORED_PAGE_TAIL}`,
};

/**
 * 派生字段带出处页、值却是空的（如违约金计付标准认不出周期，出处带违约条款页）：这一页上没有可核对的值，换成请律师
 * 对照原文填写，不说「写法可能不同」
 */
export const DERIVED_BLANK_PAGE_NOTICE =
  '这一项按律师确认的规则没能推出；下方是相关的材料页，请对照原文填写';

/** 律师修改过的字段：材料页上方的标注（#256），仍显示系统给的位置 */
export function editedNote(value: string): string {
  return value.trim() ? `已修改为 ${value}` : '已修改为空值';
}

/** 同一页命中多处、已全部框出时的说明（#256，#252 维护者决定第 2 点） */
export function multipleHitsNote(hits: number): string {
  return `本页有 ${hits} 处相同文字，已全部框出，请核对系统取的是哪一处`;
}

/** 值在材料页上命中却没画框时的说明（#256），按后端给的原因分类 */
export const NO_BOX_NOTES: Record<NoBoxReason, string> = {
  equivalent: '原文写法与左侧内容不同，未标出位置，请在本页核对',
  no_coords: '未能在本页标出位置，请在本页核对',
  scanned: '扫描页暂不标出位置，请在本页核对',
};

/**
 * 多份材料同等命中时，排第一的那份是怎么来的：system 出处现在写的就是模型写的那份（「系统所选」）；extraction 模型
 * 写的那份补读后才命中、出处被改写成了另一份没改回（后端 cited_at_extraction，PR #434 维护者决定）；none 一份都没标
 */
export type SameHitChoice = 'system' | 'extraction' | 'none';

const SAME_HIT_WHY: Record<SameHitChoice, string> = {
  system: '系统所选的来源不是原文核实出来的，请核对',
  // 审核页左侧出处写的与标签不是同一份：两份各指什么都说清，不叫它「系统所选」
  extraction:
    '左侧「来源」一栏写的是系统另挑的一份，标「最初所写」的是来源最初写的那份，系统没能确定取自哪一份，请逐份核对',
  // 模型写的文件不在候选里、出处没写文件、派生字段列上游候选等（#397 评审）
  none: '系统没能确定取自哪一份，请逐份核对',
};

/** 多份材料同等命中时的顶部说明（#256），按排第一的那份怎么来的分开写（SameHitChoice） */
export function sameHitMessage(others: number, choice: SameHitChoice): string {
  return `另有 ${others} 份材料同样命中这个值，可切换查看；${SAME_HIT_WHY[choice]}`;
}

/** 多份材料同等命中的小标签里，系统所选那份（出处现在写的就是它）的标注 */
export const CHOSEN_TAG = '（系统所选）';

/** 多份材料同等命中的小标签里，抽取时出处原本写、出处现在不写的那份的标注（SameHitChoice 的 extraction） */
export const CITED_AT_EXTRACTION_TAG = '（最初所写）';

function sameHitChoice(candidates: SameHitMaterial[]): SameHitChoice {
  const chosen = candidates.find((c) => c.chosen);
  if (!chosen) return 'none';
  return chosen.cited_at_extraction ? 'extraction' : 'system';
}

/** 还没有选中字段时的提示 */
export const PICK_A_FIELD = '点击左侧任意一项，这里显示它所在的上传材料页';

function materialUrl(runId: string, material: string): string {
  return `/api/case/${encodeURIComponent(runId)}/material/${encodeURIComponent(material)}`;
}

/** 画框说明：命中多处（已全部框出）或没画框的原因；旧后端不给 hits / no_box 时没有说明 */
function boxNotes(hits: number | undefined, noBox: NoBoxReason | null | undefined): string[] {
  if (noBox) return [NO_BOX_NOTES[noBox]];
  return hits !== undefined && hits > 1 ? [multipleHitsNote(hits)] : [];
}

/** 一页材料加上框与画框说明 */
function hitPage(
  view: MaterialPageView,
  boxes: HighlightBox[] | undefined,
  notes: string[],
): MaterialPageView {
  const withBoxes = boxes?.length ? { ...view, boxes } : view;
  return notes.length ? { ...withBoxes, notes } : withBoxes;
}

/** 材料名去掉扩展名，小标签短一些 */
function shortName(name: string): string {
  return name.replace(/\.[^.]+$/, '') || name;
}

function sameHitTab(
  runId: string,
  fieldKey: string,
  cand: SameHitMaterial,
): SameHitTab {
  // 只有后端明确给了 chosen 才标：出处里认不出是哪一份时，排第一的只是上传顺序在前；出处写的不是它时标「最初所写」
  const tag = !cand.chosen ? '' : cand.cited_at_extraction ? CITED_AT_EXTRACTION_TAG : CHOSEN_TAG;
  if (!cand.material) {
    return { label: `${shortName(cand.name)}${tag}`, text: MATERIAL_CANNOT_OPEN };
  }
  if (cand.word) {
    // Word（#247）：显示解析文字并标出这一份里的命中位置，没有分页，标签只写材料名
    const url = wordTextUrl(materialUrl(runId, cand.material));
    return { label: `${shortName(cand.name)}${tag}`, page: wordPageView(fieldKey, url, null, cand.word) };
  }
  if (!cand.page) return { label: `${shortName(cand.name)}${tag}`, text: NO_MATERIAL_PAGE };
  const page: MaterialPageView = {
    kind: 'page',
    fieldKey,
    materialUrl: materialUrl(runId, cand.material),
    page: cand.page,
  };
  return {
    label: `${shortName(cand.name)} 第 ${cand.page} 页${tag}`,
    page: hitPage(page, cand.boxes, boxNotes(cand.hits, cand.no_box)),
  };
}

/**
 * 材料面板顶部注明正在看哪个字段：律师点开材料页后看 PDF，容易忘了这是哪个字段的出处。名称与左侧字段表同一个
 * （fieldNameMap，没有中文名的退回 key）。选中了字段、面板只显示提示（派生字段没有出处页等）时同样注明；
 * 还没选中字段、断点还没点候选值（empty 不带 fieldKey）时不注明
 */
export function panelFieldLabel(view: MaterialPanelView): string | null {
  if (!view.fieldKey) return null;
  return fieldNameMap[view.fieldKey] ?? view.fieldKey;
}

/**
 * 材料面板标题条上写的字段值：与左侧字段表这一行（FieldRow）显示的一致——律师改过的原样显示改后的值（含空串），
 * 联系人等按字段表的拼法。没有选中字段、字段表里没有这一行、抽取值为 null 时为 null（标题条写「待补充」）
 */
export function panelFieldValue({ caseState, edits, selectedKey }: WorkspaceInput): string | null {
  if (selectedKey === null) return null;
  const edited = edits[selectedKey];
  if (edited !== undefined) return edited;
  if (!caseState.extracted_fields) return null;
  const row = buildReviewFields(caseState.extracted_fields).find((r) => r.key === selectedKey);
  return row?.value ?? null;
}

/**
 * 材料面板标题条上写的来源说明：左侧「来源」一栏这一行的全文。那一栏窄、只显示一行，为什么待核实、为什么留空常在
 * 被截掉的后半句里，所以在这里写全。律师改过的字段照样显示原来的来源，与左侧一致。没有选中字段、字段表里没有
 * 这一行、来源是空的时为 null（不显示）
 */
export function panelFieldSource({ caseState, selectedKey }: WorkspaceInput): string | null {
  if (selectedKey === null || !caseState.extracted_fields) return null;
  const row = buildReviewFields(caseState.extracted_fields).find((r) => r.key === selectedKey);
  return sourceText(row?.src.trim() ?? '') || null;
}

/**
 * 材料面板标题条上的状态小标：与左侧字段表这一行显示的状态相同，正常值不出标（返回 null）。字段表按提交的字段
 * （律师修改写回后）与当前校验结论（律师改字段后重算的，#216）推状态（withValidations），这里照同一口径算：
 * 律师改正待核实的值后不再标、改成空白标缺失、可选句字段清空不算缺失，重算仍判冲突的照样标冲突
 */
export function panelFieldStatus({
  caseState,
  edits,
  selectedKey,
  validations,
}: WorkspaceInput & { validations: ValidationCheck[] }): FieldStatus | null {
  if (selectedKey === null || !caseState.extracted_fields) return null;
  const submitted = applyEditMap(caseState.extracted_fields, edits);
  const row = buildReviewFields(submitted, validations).find((r) => r.key === selectedKey);
  return !row || row.status === 'normal' ? null : row.status;
}

export function materialPanelView(input: WorkspaceInput): MaterialPanelView {
  const { edits, selectedKey } = input;
  const view = baseView(input);
  const edited = selectedKey === null ? undefined : edits[selectedKey];
  if (edited === undefined) return view;
  // 律师修改后仍显示系统给的位置（有框照画），顶部标注改成了什么（#256）
  return { ...view, notes: [editedNote(edited), ...(view.notes ?? [])] };
}

function baseView({ caseState, selectedKey }: WorkspaceInput): MaterialPanelView {
  if (!selectedKey) return { kind: 'empty', message: PICK_A_FIELD };
  const loc = caseState.material_locations?.[selectedKey];
  // 下面的 empty 都是选中了字段、只显示提示：带上 fieldKey，面板顶部照样注明当前字段
  const hint = (message: string): MaterialEmptyView => ({
    kind: 'empty',
    fieldKey: selectedKey,
    message,
  });
  if (!loc) return hint(NO_MATERIAL_PAGE);
  if (loc.reason === 'derived') {
    const source = loc.source ?? 'rule';
    if (!loc.material || !loc.page) {
      return hint(isUnfilled(caseState, selectedKey) ? DERIVED_BLANK_NOTE : DERIVED_NOTES[source]);
    }
    // 出处沿用了上游材料与页码：跳到这一页，不画框（后端也不给）——派生值不一定与原文逐字相同，
    // 用醒目的 notice 告诉律师值是推出来的，免得在这一页里来回找；值是空的，请律师对照这一页填写。
    // 出处没写页码（page_from_anchor）时这一页是系统找到的上游原文所在页（名称、违约条款等），
    // 不一定是出处说的位置，换一句提示
    const pageNotices = loc.page_from_anchor ? DERIVED_ANCHORED_PAGE_NOTICES : DERIVED_PAGE_NOTICES;
    return {
      kind: 'page',
      fieldKey: selectedKey,
      materialUrl: materialUrl(caseState.run_id, loc.material),
      page: loc.page,
      notice: isBlankValue(caseState, selectedKey)
        ? DERIVED_BLANK_PAGE_NOTICE
        : pageNotices[source],
    };
  }
  if (loc.reason === 'same_hit') {
    const tabs = loc.candidates.map((c) => sameHitTab(caseState.run_id, selectedKey, c));
    if (tabs.length === 0) return hint(NO_MATERIAL_PAGE);
    const view: MaterialSameHitView = {
      kind: 'same_hit',
      fieldKey: selectedKey,
      message: sameHitMessage(tabs.length - 1, sameHitChoice(loc.candidates)),
      tabs,
    };
    // 派生字段列的是上游字段的候选（#354）：注明值是推出来的，免得律师在候选页里找这个值；值是空的，请律师对照填写
    if (!loc.source) return view;
    const note = isBlankValue(caseState, selectedKey)
      ? DERIVED_BLANK_PAGE_NOTICE
      : DERIVED_SAME_HIT_NOTE;
    return { ...view, notes: [note] };
  }
  if (loc.reason === 'missing') {
    return {
      kind: 'missing',
      fieldKey: selectedKey,
      message: FIELD_NOT_FOUND,
      materials: loc.materials.map(({ name, material, read, unread, word }) =>
        material
          ? word
            ? { name, materialUrl: wordTextUrl(materialUrl(caseState.run_id, material)), read, unread, word }
            : { name, materialUrl: materialUrl(caseState.run_id, material), read, unread }
          : { name, read, unread, tag: CANNOT_OPEN_TAG },
      ),
    };
  }
  if (loc.reason === 'not_found_unviewable') {
    return hint(loc.cause === 'cannot_open' ? MATERIAL_CANNOT_OPEN : CITED_PAGE_UNAVAILABLE);
  }
  if (loc.reason === 'conflict') {
    if (loc.sources.length === 0) return hint(NO_MATERIAL_PAGE);
    return {
      kind: 'conflict',
      fieldKey: selectedKey,
      message: loc.sources.length === 1 ? SINGLE_SOURCE : CONFLICT_SOURCES,
      tabs: loc.sources.map((src) => sourceTab(caseState, selectedKey, src)),
      active: 0,
    };
  }
  if (loc.word) {
    const url = wordTextUrl(materialUrl(caseState.run_id, loc.material));
    return wordPageView(selectedKey, url, loc.reason, loc.word);
  }
  const view: MaterialPageView = {
    kind: 'page',
    fieldKey: selectedKey,
    materialUrl: materialUrl(caseState.run_id, loc.material),
    page: loc.page,
  };
  // 原文未找到：这一页是模型出处写的页，值没在这里找到，不画框（后端也不给），只提示律师核对（#254）
  if (loc.reason === 'not_found') return { ...view, notice: VALUE_NOT_ON_PAGE };
  // 画不画框由后端按出处页是不是文字页、坐标搜不搜得到定（#252），与 normal / ocr_uncertain 无关；
  // 没画框的原因、同页多处由后端分类给出，这里只换成说明文字（#256）
  return hitPage(view, loc.boxes, boxNotes(loc.hits, loc.no_box));
}

/**
 * 缺失字段的读过 / 没读过页列表里，律师点了某份上传材料的某一页（#254）：显示这一页。字段不在这一页上，不画框、
 * 不提示；面板自己负责「返回列表」。
 */
export function missingFieldPageView(
  view: MaterialMissingView,
  url: string,
  page: number,
  word = false,
): MaterialPageView {
  const pageView: MaterialPageView = { kind: 'page', fieldKey: view.fieldKey, materialUrl: url, page };
  // Word（#247）：显示系统读出的文字，同样不标位置
  return word ? { ...pageView, word: wordTextView() } : pageView;
}

/** 系统给的字段值，不看律师改成了什么（律师的修改在 edits 里）；案件状态没带这个字段时为 undefined */
function systemValue(caseState: WorkspaceCase, key: string): unknown {
  const node = (caseState.extracted_fields as Record<string, unknown> | undefined)?.[key];
  return node && typeof node === 'object' ? (node as { value?: unknown }).value : undefined;
}

/** 系统给的字段值算缺失（`isMissingValue`）；案件状态没带字段时不算，照常提示 */
function isBlankValue(caseState: WorkspaceCase, key: string): boolean {
  return isMissingValue(key, systemValue(caseState, key));
}

/** 系统没有填值：比 isBlankValue 多算可选句字段的空串——按规则不写不是缺失，但同样没有可核对的值（#581） */
function isUnfilled(caseState: WorkspaceCase, key: string): boolean {
  const value = systemValue(caseState, key);
  return value === null || (typeof value === 'string' && value.trim() === '');
}

/** 字段出处文字（冲突来源定不到页时显示） */
function fieldSrc(caseState: WorkspaceCase, key: string): string {
  const node = (caseState.extracted_fields as Record<string, unknown> | undefined)?.[key];
  const src = node && typeof node === 'object' ? (node as { src?: unknown }).src : undefined;
  return typeof src === 'string' && src.trim() ? sourceText(src.trim()) : '来源未注明';
}

/** 上传材料名去掉扩展名，小标签短一些 */
function materialName(name: string | null): string {
  return name ? name.replace(/\.[^.]+$/, '') : '上传材料';
}

/**
 * 冲突字段的一个来源小标签：能跳页的口径同单一定位——原文未找到的提示核对、不画框，画不画框由后端定；
 * 定不到页的显示来源字段的出处文字
 */
function sourceTab(
  caseState: WorkspaceCase,
  fieldKey: string,
  src: ConflictSource,
): ConflictSourceTab {
  if (!src.material || !src.page) {
    return {
      sourceField: src.field,
      label: fieldNameMap[src.field] ?? '来源',
      text: `${SOURCE_WITHOUT_PAGE}${fieldSrc(caseState, src.field)}`,
    };
  }
  if (src.word) {
    // 来源是 Word（#247）：显示 Word 解析文字，没有分页，标签只写材料名
    const url = wordTextUrl(materialUrl(caseState.run_id, src.material));
    const word = wordPageView(fieldKey, url, src.reason, src.word);
    return { sourceField: src.field, label: materialName(src.name), page: word };
  }
  const page: MaterialPageView = {
    kind: 'page',
    fieldKey,
    materialUrl: materialUrl(caseState.run_id, src.material),
    page: src.page,
  };
  const shown =
    src.reason === 'not_found'
      ? { ...page, notice: VALUE_NOT_ON_PAGE }
      : src.boxes?.length
        ? { ...page, boxes: src.boxes }
        : page;
  return { sourceField: src.field, label: `${materialName(src.name)} 第 ${src.page} 页`, page: shown };
}

/** 断点选择时律师点的候选值：哪个字段的哪个候选 */
export interface CandidateFocus {
  fieldKey: string;
  option: FieldOption;
}

export interface CandidateInput {
  caseState: WorkspaceCase & Partial<Pick<CaseState, 'pending'>>;
  /** 律师点的候选值；还没点时为 null */
  focus: CandidateFocus | null;
}

/**
 * 断点选择时的材料面板（#255）：律师点某个候选值，显示它的来源——按候选的结构化来源 source_fields 从冲突字段的
 * 材料定位里取对应来源，各成一个小标签。候选没有结构化来源（升级前的会话）或是推算值（空列表）时退回显示候选的
 * 出处文字，不报错。只显示来源，不替律师选：选哪个值仍由律师在左侧决定。
 * 断点没有带来源的候选值（如台数确认断点只给几个台数）时没有可显示的来源。
 */
export function candidateSourceView({ caseState, focus }: CandidateInput): MaterialPanelView {
  const options = Object.values(caseState.pending?.field_options ?? {});
  if (!options.some((list) => list.length > 0)) return { kind: 'empty', message: NO_MATERIAL_PAGE };
  if (!focus) return { kind: 'empty', message: PICK_A_CANDIDATE };
  const { fieldKey, option } = focus;
  const loc = caseState.material_locations?.[fieldKey];
  const sources = loc?.reason === 'conflict' ? loc.sources : [];
  const tabs = (option.source_fields ?? []).map((field) =>
    sourceTab(
      caseState,
      fieldKey,
      sources.find((s) => s.field === field) ?? {
        field,
        name: null,
        material: null,
        page: null,
        reason: null,
      },
    ),
  );
  if (tabs.length === 0) {
    return {
      kind: 'conflict',
      fieldKey,
      message: CANDIDATE_TEXT_ONLY,
      tabs: [{ sourceField: null, label: '来源说明', text: sourceText(option.source) }],
      active: 0,
    };
  }
  return { kind: 'conflict', fieldKey, message: CANDIDATE_SOURCES, tabs, active: 0 };
}

/**
 * 断点里某个字段不带来源的快捷候选（pending.options）：同一字段已有带来源的候选（field_options，如台数确认断点的
 * 各来源台数）时不再显示，免得同样的台数出现两遍；升级前的断点只有 options，照旧显示
 */
export function plainOptions(pending: PendingDecision, key: string): string[] {
  return pending.field_options?.[key]?.length ? [] : pending.options;
}

/**
 * 断点输入框的初值：每个待决字段取当前抽取值，律师据冲突说明修正。输入状态由不随布局切换卸载的父组件持有
 * （工作区跨 1280 宽换布局时断点表单会重新挂载，PR #310 Codex 评审），这里只算初值。
 *
 * 台数确认断点不取抽取值，一开始是空的：抽取模型给的台数多是签约台数，不能证明已验收，预填后律师不改就提交会记为
 * 律师确认（维护者决定 2026-12-29，#560）。候选台数仍列在输入框下方，由律师点选或自己填
 */
export function pendingInputs(
  pending: PendingDecision,
  fields: ExtractedFields,
): Record<string, string> {
  const raw = fields as unknown as Record<string, { value?: unknown } | undefined>;
  const init: Record<string, string> = {};
  for (const key of pending.field_keys) {
    const asksQty = pending.kind === 'confirm' && key === 'elevator_qty';
    const value = asksQty ? null : raw[key]?.value;
    init[key] = value === null || value === undefined ? '' : String(value);
  }
  return init;
}

/** 右侧侧栏的标签：「材料」与另一个（审核页是「需处理」清单，断点页是「核对结果」） */
export type SidebarTab = 'overview' | 'material';

/** 选中字段后的下一个状态，以及要上报的「查看字段材料」事件 */
export interface FieldSelection {
  selectedKey: string;
  tab: SidebarTab;
  /** 抽屉档（<1280）点字段时滑出；并排档无效果，进入抽屉档时会先收起 */
  drawerOpen: boolean;
  /** 字段表要滚到的行；不用滚时为 null */
  jump: { key: string } | null;
  reportField: string | null;
}

/**
 * 在字段表里选中（点某行、按方向键）：右侧切到「材料」。上一次从清单跳来的位置作废：窄窗口里字段表会重新挂载，
 * 留着就会滚回旧的那一行。
 * 每次选中一个字段报一次「查看字段材料」（#244 统计用，只带字段 key）；再点已选中的字段（如点值去编辑）不算新的
 * 一次。事件与材料下载分开：PDF.js 对一份材料发多次分段请求，不影响计数。
 */
export function selectField(current: string | null, next: string): FieldSelection {
  return {
    selectedKey: next,
    tab: 'material',
    drawerOpen: true,
    jump: null,
    reportField: next === current ? null : next,
  };
}

/** 从「需处理」清单点来：选中，并让字段表滚到这一行。每次给一个新对象，同一字段再点一次也照样滚 */
export function jumpToField(current: string | null, next: string): FieldSelection {
  return { ...selectField(current, next), jump: { key: next } };
}

/**
 * 按键时焦点在哪：text 为输入框（正在编辑字段值）；control 为行内按钮等可操作控件；other 为字段行或表格本身
 */
export type FieldKeyTarget = 'text' | 'control' | 'other';

export interface FieldKeyInput {
  /** 审核页显示的字段 key，按显示顺序（分组后、「只看需处理的」筛过），不显示的字段不在里面 */
  order: readonly string[];
  selectedKey: string | null;
  key: string;
  target: FieldKeyTarget;
}

/**
 * 键盘逐项核对的结果：选中另一个字段（材料面板跟着跳）、开始编辑当前字段，或到首尾停在原处
 * （stay：选中不变，但仍拦下方向键，不让表格被浏览器默认行为滚走、把选中行滚出视野）
 */
export type FieldKeyAction =
  | { kind: 'select'; key: string }
  | { kind: 'edit'; key: string }
  | { kind: 'stay' };

/**
 * 键盘逐项核对（#258）：↑ / ↓ 在审核页显示的字段之间切换，回车编辑当前字段；返回 null 表示不处理这个键，
 * 交给浏览器（如在输入框里移动光标、按钮自己响应回车）。
 * - 正在编辑时一律不处理：方向键照常移动光标，回车由输入框提交。
 * - 到第一个 / 最后一个再按不绕回另一头：律师从上到下核对到底，不会被悄悄带回开头。
 * - 还没选中、或选中的字段已不显示（如勾了「只看需处理的」）时，↑ / ↓ 都从第一个显示的字段开始。
 * - 焦点在按钮上按回车交给按钮本身：值按钮点了就是编辑，「反馈」按钮按回车应打开反馈而不是编辑。
 */
export function fieldKeyAction({
  order,
  selectedKey,
  key,
  target,
}: FieldKeyInput): FieldKeyAction | null {
  if (target === 'text' || order.length === 0) return null;
  const index = selectedKey === null ? -1 : order.indexOf(selectedKey);
  if (key === 'Enter') {
    return target === 'other' && index >= 0 ? { kind: 'edit', key: order[index] } : null;
  }
  if (key !== 'ArrowDown' && key !== 'ArrowUp') return null;
  if (index < 0) return { kind: 'select', key: order[0] };
  const next = index + (key === 'ArrowDown' ? 1 : -1);
  return next >= 0 && next < order.length ? { kind: 'select', key: order[next] } : { kind: 'stay' };
}

/** 材料面板加载失败提示的统一开头，后面接原因和该怎么做 */
const LOAD_FAILED = '上传材料加载失败：';

/** 材料下载接口回 401（登录过期）时的提示：PDF.js 不走前端统一处理登录过期的逻辑，只能提示律师重新登录 */
export const MATERIAL_LOGIN_EXPIRED = `${LOAD_FAILED}登录已过期，请重新登录`;

/** 材料下载接口回 404（会话过期、不是本人的会话或材料已清除，接口不区分）时的提示 */
export const MATERIAL_EXPIRED = `${LOAD_FAILED}会话可能已过期，请刷新页面后重试`;

/** 材料下载接口回 5xx 时的提示 */
export const MATERIAL_SERVER_ERROR = `${LOAD_FAILED}服务器出错，请稍后重试`;

/** PDF.js 解析不了下载到的文件（InvalidPDFException）时的提示 */
export const MATERIAL_UNREADABLE = `${LOAD_FAILED}上传材料无法打开，请核对文件；要换一份，请在「核对信息」一步点「补充材料」`;

/** 其余加载失败（网络中断、其他 4xx 等）时的提示 */
export const MATERIAL_LOAD_FAILED = `${LOAD_FAILED}网络问题，请重试`;

/**
 * 上传材料加载失败时材料面板显示的提示，按原因区分（报错写明原因）。PDF.js 把下载接口的非 2xx 响应报成
 * ResponseException，带 HTTP 状态 status；文件解析不了报成 name 为 InvalidPDFException 的错误。这里按结构读
 * status / name，不引用 PDF.js，视图模型不把 PDF.js 带进入口 chunk。
 */
export function materialLoadErrorMessage(error: unknown): string {
  const { name, status } = (error ?? {}) as { name?: unknown; status?: unknown };
  if (status === 401) return MATERIAL_LOGIN_EXPIRED;
  if (status === 404) return MATERIAL_EXPIRED;
  if (typeof status === 'number' && status >= 500) return MATERIAL_SERVER_ERROR;
  if (name === 'InvalidPDFException') return MATERIAL_UNREADABLE;
  return MATERIAL_LOAD_FAILED;
}
