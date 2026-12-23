// 起诉登记表（#392）的前端口径：状态文字、附件文件名拆分、默认显示的月份与筛选条件、导入时的选择。时间按北京时间
export type RegisterStatus =
  | 'not_started'
  | 'in_progress'
  | 'generated'
  | 'expired'
  | 'check'
  | 'external'
  | 'ignored';

/** 与后端 services/register_match.py 的 STATUS_LABELS 一致；顺序是筛选列表与排序的顺序 */
export const STATUS_LABEL: Record<RegisterStatus, string> = {
  not_started: '未开始',
  check: '请核对',
  in_progress: '进行中',
  expired: '到期未完成',
  generated: '已生成起诉状',
  external: '系统外完成',
  ignored: '不用处理',
};
export const STATUS_ORDER = Object.keys(STATUS_LABEL) as RegisterStatus[];
/** 还要有人处理的状态 */
export const UNFINISHED: RegisterStatus[] = ['not_started', 'check', 'in_progress', 'expired'];

// 页面上写给管理员、律师看的天数只在这里改，须与后端一致
/** 收到超过这么多天仍没开始的标红；= 后端 services/register_match.py 的 OVERDUE_DAYS */
export const OVERDUE_DAYS = 3;
/** 完成后保留的天数；= 后端 config.REGISTER_RETENTION_DAYS，部署时改了那边，这里要一起改 */
export const REGISTER_RETENTION_DAYS = 180;

export interface RegisterCase {
  ref: string;
  contract_no: string;
  defendant: string;
  project_site: string;
  lawyer: string | null;
  started_at: number;
  generated_at: number | null;
}

export interface EntryValues {
  defendant: string;
  contract_no: string;
  /** 收到邮件日期，2026-12-23 */
  received_on: string;
  note: string;
}

export interface RegisterEntry extends EntryValues {
  id: string;
  status: RegisterStatus;
  lawyer: string | null;
  project_site: string | null;
  started_at: number | null;
  generated_at: number | null;
  /** 收到超过 OVERDUE_DAYS 天仍没开始 */
  overdue: boolean;
  /** 有案件是管理员人工对上的 */
  linked: boolean;
  /** 要管理员核对是不是同一件的案件 */
  candidates: RegisterCase[];
  updated_at: number;
  updated_by: string | null;
  version: number;
}

export interface Register {
  today: string;
  entries: RegisterEntry[];
  /** 生成过起诉状、却没对上任何登记的案件 */
  unregistered: RegisterCase[];
  synced: boolean;
}

// ── 附件文件名 ────────────────────────────────────────────────────────────────

const FILE_EXT = /(\.(pdf|ofd|docx?|wps|xlsx?|et|jpe?g|png|tiff?|bmp|zip|rar|7z|eml|msg))+$/i;
const ORG =
  '(?:公司|集团|中心|医院|学校|大学|学院|委员会|合作社|酒店|工厂|银行|事务所|管理处|管理局|厂|局)';
const ORG_SUFFIX = new RegExp(`${ORG}([（(][^（()）]*[）)])?$`);
/** 编号前面紧挨着数字、字母（中间可隔符号、空格）：可能只认出了编号的后半截，如「2025AZ0012」 */
const NUMBER_STARTS_EARLIER = /[A-Za-z0-9][^\p{L}\p{N}]*$/u;
/**
 * 编号后面还接着数字、字母、短括号或「补」「等」「之一」「和 2」这类字样（中间可隔符号、空格）：可能漏了后半截，
 * 或不止一个编号，如「AH9000001-02」「AH9000001（1）」「AH9000001补1」「AH9000001等三份」
 */
const NUMBER_GOES_ON =
  /^[^\p{L}\p{N}（(【[]*([A-Za-z\p{N}]|[（(【[][^（()）【】[\]]{0,6}[）)】\]]|补|等|之[一二三四五六七八九十\d]|[和与及至][A-Za-z\d])/u;
/** 名称不是从头开始的：以数字、编号、括号或「起诉」「关于」「转发」这类字样开头 */
const NOT_NAME_START =
  /^(\d|[A-Za-z]+[^\p{L}\p{N}]*\d|[（(]|关于|转发|回复|申请|要求|原告|被告|附件)/u;
/** 不止一个主体、带着「某某诉某某」「关于某某」，或夹着没认出的编号（「合同AH 9000001某某公司」） */
const NOT_ONE_NAME = new RegExp(`诉|关于|${ORG}[与和及]|公司.*[^分]公司|\\d{4,}`);
const EDGE = /^[\s\-_—–/、，,.。+]+|[\s\-_—–/、，,.。+]+$/g;

export interface AttachmentName {
  contract_no: string;
  defendant: string;
}

/**
 * 从附件文件名拆出合同编号和被告名称，如「AH9000001南京虚构置业有限公司诉讼审批表.pdf」。
 *
 * 拆不准的留空，由管理员自己填：填错了不容易看出来，编号差一截就对不上案件，已经做了的也会显示「未开始」。
 * - 有几个编号，或编号前后还连着别的数字、字母、括号：都留空，这时名称里也可能混进了编号的一截；
 * - 编号前后都有内容（「张三AH9000001南京虚构公司」）：只填编号，不知道哪一段是名称；
 * - 名称不在「审批表」之前、不像单位名称，或不止一个主体：名称留空。
 */
export function parseAttachmentName(name: string): AttachmentName {
  const base = name
    .replace(/[\p{Cc}\p{Cf}]/gu, '')
    .trim()
    .replace(/^.*\\/, '')
    .replace(/^([A-Za-z]:|file:|[~.]*)\/.*\//, '') // 只去完整路径；「AH9000001/02」里的斜杠属于编号
    .replace(/[Ａ-Ｚａ-ｚ０-９．]/g, (c) => String.fromCharCode(c.charCodeAt(0) - 0xfee0))
    .replace(FILE_EXT, '');
  const numbers = [...new Set(base.match(/[A-Za-z]+\d{4,}/g) ?? [])];
  if (numbers.length > 1) return { contract_no: '', defendant: '' };
  const contract_no = numbers[0] ?? '';
  if (contract_no) {
    const around = base.split(contract_no);
    if (
      around.slice(0, -1).some((s) => NUMBER_STARTS_EARLIER.test(s)) ||
      around.slice(1).some((s) => NUMBER_GOES_ON.test(s))
    )
      return { contract_no: '', defendant: '' };
  }

  // 名称在「诉讼审批表」「起诉审批表」这类字样之前
  const end = base.search(/(诉讼|起诉|仲裁)?(案件)?审批表/);
  const head = end < 0 ? '' : base.slice(0, end);
  const parts = (contract_no ? head.split(contract_no) : [head])
    .map((s) => s.replace(EDGE, ''))
    .filter(Boolean);
  const defendant = parts.length === 1 ? parts[0] : '';
  const clean =
    /^[\u4e00-\u9fffA-Za-z0-9（）()·\s]+$/.test(defendant) &&
    ORG_SUFFIX.test(defendant) &&
    !NOT_NAME_START.test(defendant) &&
    !NOT_ONE_NAME.test(defendant);
  return { contract_no, defendant: clean ? defendant : '' };
}

/**
 * 粘贴或改动附件文件名后，两个框里各填什么。filled 是上一次自动填进去的：框里还是它就先清掉，免得留下前一个
 * 文件的编号；管理员手改过的保留，不覆盖。返回的 filled 是这一次自动填进去的，留给下一次用。
 */
export function fillFromAttachment(
  current: AttachmentName,
  filled: AttachmentName,
  name: string,
): { values: AttachmentName; filled: AttachmentName } {
  const parsed = parseAttachmentName(name);
  const kept = (key: keyof AttachmentName) =>
    current[key].trim() !== '' && current[key] !== filled[key];
  const pick = (key: keyof AttachmentName) => (kept(key) ? current[key] : parsed[key]);
  const auto = (key: keyof AttachmentName) => (kept(key) ? '' : parsed[key]);
  return {
    values: { contract_no: pick('contract_no'), defendant: pick('defendant') },
    filled: { contract_no: auto('contract_no'), defendant: auto('defendant') },
  };
}

// ── 筛选 ──────────────────────────────────────────────────────────────────────

/** 日期范围，两头都算在内；不填的一头不限 */
export interface DateRange {
  from?: string;
  to?: string;
}

export const looseText = (s: string) => s.normalize('NFKC').replace(/[\s\p{Cc}\p{Cf}]+/gu, '').toLowerCase();

/** 按文字筛选：不计空格、看不见的字符、大小写、全角半角（与后端 register_match.normalize_key 一致） */
export function textMatches(value: string, query: string): boolean {
  return looseText(value).includes(looseText(query));
}

/** day 为空（如还没生成）时，只要限定了范围就不算 */
export function inRange(day: string | null, range: DateRange): boolean {
  if (!range.from && !range.to) return true;
  if (!day) return false;
  return (!range.from || day >= range.from) && (!range.to || day <= range.to);
}

/** 月份（2026-12）→ 当月第一天到最后一天 */
export function monthRange(month: string): Required<DateRange> {
  const [y, m] = month.split('-').map(Number);
  const last = new Date(Date.UTC(y, m, 0)).getUTCDate();
  return { from: `${month}-01`, to: `${month}-${last}` };
}

/** 日期范围正好是一整个月时返回那个月，否则为空 */
export function monthOf(range: DateRange | undefined): string {
  const month = range?.from?.slice(0, 7) ?? '';
  if (!month) return '';
  const whole = monthRange(month);
  return whole.from === range?.from && whole.to === range?.to ? month : '';
}

/** 本月以前收到的、还没完成的 */
export function earlierUnfinished(entries: RegisterEntry[], today: string): RegisterEntry[] {
  const first = `${today.slice(0, 7)}-01`;
  return entries.filter((e) => e.received_on < first && UNFINISHED.includes(e.status));
}

/** 「以前月份」的日期范围：到上月最后一天 */
export function beforeThisMonth(today: string): DateRange {
  const [y, m] = today.split('-').map(Number);
  return { to: new Date(Date.UTC(y, m - 1, 0)).toISOString().slice(0, 10) };
}

// ── 时间 ──────────────────────────────────────────────────────────────────────

/** 秒级时间戳 → 「2026-12-23 15:20」 */
export function formatDateTime(seconds: number): string {
  return new Date((seconds + 8 * 3600) * 1000).toISOString().slice(0, 16).replace('T', ' ');
}

export const dayOf = (seconds: number | null) =>
  seconds === null ? null : formatDateTime(seconds).slice(0, 10);

export function daysSince(day: string, today: string): number {
  return Math.round((Date.parse(today) - Date.parse(day)) / 86_400_000);
}

// ── 导入 ──────────────────────────────────────────────────────────────────────

export interface ImportTarget {
  entry_id: string;
  version: number;
  received_on: string;
  values: EntryValues;
  changes: { label: string; old: string; new: string }[];
}

export interface ImportRow {
  row: number;
  kind: 'add' | 'update' | 'choose' | 'same' | 'error';
  values: EntryValues | null;
  targets: ImportTarget[];
  message: string;
  /** 可以选「新增一条」；同一编号同一天已有登记的不行，后端会拒绝 */
  can_add: boolean;
}

export interface ImportPreview {
  source_file: string;
  rows: ImportRow[];
}

export interface ImportItem {
  values: EntryValues;
  entry_id?: string;
  version?: number;
}

/** 一行怎么处理：新增、不导入，或更新某条登记；没选为空 */
export type ImportChoice =
  | { kind: 'add' }
  | { kind: 'skip' }
  | { kind: 'update'; entryId: string }
  | null;

/** 没登记过的默认新增，内容不同的默认更新（管理员可以改成不导入）；编号相同但日期不同的必须自己选 */
export function defaultChoice(row: ImportRow): ImportChoice {
  if (row.kind === 'add') return { kind: 'add' };
  if (row.kind === 'update') return { kind: 'update', entryId: row.targets[0].entry_id };
  return row.kind === 'choose' ? null : { kind: 'skip' };
}

/** 选了更新的那条登记；不是更新时为空 */
export function chosenTarget(row: ImportRow, choice: ImportChoice): ImportTarget | undefined {
  if (choice?.kind !== 'update') return undefined;
  return row.targets.find((t) => t.entry_id === choice.entryId);
}

export function importItems(rows: ImportRow[], choices: Map<number, ImportChoice>): ImportItem[] {
  return rows.flatMap((row): ImportItem[] => {
    const choice = choices.get(row.row);
    if (!row.values || !choice) return [];
    if (choice.kind === 'add') return [{ values: row.values }];
    const target = chosenTarget(row, choice);
    return target
      ? [{ values: target.values, entry_id: target.entry_id, version: target.version }]
      : [];
  });
}
