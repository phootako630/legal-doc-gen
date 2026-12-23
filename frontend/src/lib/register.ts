// 起诉登记表（#392）的前端口径：状态文字、附件文件名拆分、默认显示的月份与筛选条件、导入时的选择。时间按北京时间
export type RegisterStatus =
  | 'not_started'
  | 'in_progress'
  | 'generated'
  | 'expired'
  | 'check'
  | 'external'
  | 'ignored';

/** 与后端 routers/register.py 的 STATUS_LABELS 一致；顺序是筛选列表与排序的顺序 */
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
  /** 收到超过 3 天仍没开始 */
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

const ORG_SUFFIX =
  /(公司|集团|中心|医院|学校|大学|学院|委员会|合作社|酒店|工厂|银行|事务所|管理处|管理局|厂|局)([（(][^（()）]*[）)])?$/;

/**
 * 从附件文件名拆出合同编号和被告名称，如「AH9000001南京虚构置业有限公司诉讼审批表.pdf」。
 * 拆不出的为空：有几个编号、名称不像单位名称的都不猜，由管理员自己填。
 */
export function parseAttachmentName(name: string): { contract_no: string; defendant: string } {
  const base = name
    .trim()
    .replace(/^.*[\\/]/, '')
    .replace(/[Ａ-Ｚａ-ｚ０-９]/g, (c) => String.fromCharCode(c.charCodeAt(0) - 0xfee0));
  const numbers = [...new Set(base.match(/[A-Za-z]+\d{4,}/g) ?? [])];
  const contract_no = numbers.length === 1 ? numbers[0] : '';
  // 名称在「诉讼审批表」「起诉审批表」这类字样之前
  const end = base.search(/(诉讼|起诉|仲裁)?(案件)?审批表/);
  const defendant = (end < 0 ? '' : base.slice(0, end))
    .replace(contract_no, '')
    .replace(/^[\s\-_—–、，,.。+]+|[\s\-_—–、，,.。+]+$/g, '');
  const clean = /^[\u4e00-\u9fffA-Za-z0-9（）()·\s]+$/.test(defendant) && ORG_SUFFIX.test(defendant);
  return { contract_no, defendant: clean && numbers.length <= 1 ? defendant : '' };
}

// ── 筛选 ──────────────────────────────────────────────────────────────────────

/** 日期范围，两头都算在内；不填的一头不限 */
export interface DateRange {
  from?: string;
  to?: string;
}

export const looseText = (s: string) => s.normalize('NFKC').replace(/\s+/g, '').toLowerCase();

/** 按文字筛选：不计空格、大小写、全角半角 */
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

/** 一行怎么处理：新增、不导入，或更新某条登记（登记编号）；没选为空 */
export type ImportChoice = 'add' | 'skip' | string | null;

/** 没登记过的默认新增，内容不同的默认更新（管理员可以改成不导入）；编号相同但日期不同的必须自己选 */
export function defaultChoice(row: ImportRow): ImportChoice {
  if (row.kind === 'add') return 'add';
  if (row.kind === 'update') return row.targets[0].entry_id;
  return row.kind === 'choose' ? null : 'skip';
}

export function importItems(rows: ImportRow[], choices: Map<number, ImportChoice>): ImportItem[] {
  return rows.flatMap((row): ImportItem[] => {
    const choice = choices.get(row.row);
    if (!row.values || !choice || choice === 'skip') return [];
    if (choice === 'add') return [{ values: row.values }];
    const target = row.targets.find((t) => t.entry_id === choice);
    return target
      ? [{ values: target.values, entry_id: target.entry_id, version: target.version }]
      : [];
  });
}
