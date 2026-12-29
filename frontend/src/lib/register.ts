// 起诉登记表（#392）的前端口径：状态文字、指派律师、以前月份没完成的、导入时的选择。月份与筛选在 register-filter.ts
import { shortDay, shortTime } from './short-time';

export type RegisterStatus =
  | 'not_started'
  | 'in_progress'
  | 'generated'
  | 'expired'
  | 'check'
  | 'external'
  | 'ignored';

/** 与后端 services/register_match.py 的 STATUS_LABELS 一致；顺序是按状态排序的顺序 */
export const STATUS_LABEL: Record<RegisterStatus, string> = {
  not_started: '未开始',
  check: '请核对',
  in_progress: '进行中',
  expired: '案件已过期，需重做',
  generated: '已生成起诉状',
  external: '未用系统，已完成',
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

/** 要管理员核对的案件；counted_on 是它现在算在的那条登记，没算在任何一条上为空 */
export interface RegisterCandidate extends RegisterCase {
  counted_on: { received_on: string; note: string } | null;
}

/** 可以指派的律师（启用中的账号）；同名的 name 里已带账号名区分 */
export interface Lawyer {
  username: string;
  name: string;
}

/** 一次指派：before 为空是原来没指派，assignee 为空是取消指派；都是显示的名字 */
export interface Assignment {
  before: string | null;
  assignee: string | null;
  at: number;
  by: string | null;
}

/** 登记指派给了谁；active 为 false 是账号已停用，要改派 */
export interface Assignee extends Lawyer {
  active: boolean;
}

export interface EntryValues {
  defendant: string;
  contract_no: string;
  /** 收到邮件日期，2026-12-23 */
  received_on: string;
  note: string;
  /** 指派律师的账号名，没指派为空 */
  assignee: string | null;
}

export interface RegisterEntry extends Omit<EntryValues, 'assignee'> {
  id: string;
  status: RegisterStatus;
  /** 管理员指派的律师；实际发起案件的是 lawyer（经办律师），两者可以不同 */
  assignee: Assignee | null;
  /** 现在的指派律师点「已收到」的时间 */
  acknowledged_at: number | null;
  /** 还没开始，指派律师也还没点「已收到」 */
  awaiting_receipt: boolean;
  /** 先后指派给过谁，先发生的在前；本功能上线前的没有记录 */
  assignments: Assignment[];
  lawyer: string | null;
  project_site: string | null;
  started_at: number | null;
  generated_at: number | null;
  /** 收到超过 OVERDUE_DAYS 天仍没开始 */
  overdue: boolean;
  /** 有案件是管理员人工对上的 */
  linked: boolean;
  /** 要管理员核对是不是同一件的案件 */
  candidates: RegisterCandidate[];
  updated_at: number;
  updated_by: string | null;
  version: number;
}

export interface Register {
  today: string;
  entries: RegisterEntry[];
  /** 生成过起诉状、却没对上任何登记的案件 */
  unregistered: RegisterCase[];
  /** 可以指派的律师 */
  lawyers: Lawyer[];
  synced: boolean;
}

// ── 指派律师 ──────────────────────────────────────────────────────────────────

/** 登记里可以编辑的几项，编辑弹窗与保存用 */
export function entryValues(e: RegisterEntry): EntryValues {
  const { defendant, contract_no, received_on, note, assignee } = e;
  return { defendant, contract_no, received_on, note, assignee: assignee?.username ?? null };
}

export const assigneeName = (a: Assignee) => (a.active ? a.name : `${a.name}（已停用）`);

/** 指派律师的选项：可以指派的，加上现在指派着、但已停用的那位（不改就保留，不会悄悄取消） */
export function assigneeChoices(lawyers: Lawyer[], current: Assignee | null): Lawyer[] {
  if (!current || lawyers.some((l) => l.username === current.username)) return lawyers;
  return [{ username: current.username, name: assigneeName(current) }, ...lawyers];
}

/** 还没人办的登记，指派律师看到了没有：管理员据此分清该催办，还是律师还没看到 */
function receiptText(e: RegisterEntry, today: string): string {
  if (e.acknowledged_at !== null) return `已确认收到（${shortTime(e.acknowledged_at, today)}）`;
  return e.awaiting_receipt ? '已指派，还没确认收到' : '已指派';
}

/** 这条归谁：有人办了的是经办律师，没有的是指派律师，都没有为空。几个账号同名时名字已带账号名 */
export const personOf = (e: RegisterEntry) => e.lawyer ?? e.assignee?.name ?? null;

/** 「律师」一列写谁：有人办了写经办律师，没有的写指派律师；warn 是指派给了已停用的账号 */
export function personLines(
  e: RegisterEntry,
  today: string,
): { name: string; detail: string; warn: boolean } | null {
  const { lawyer, assignee } = e;
  const warn = assignee?.active === false;
  const name = personOf(e);
  if (name === null) return null;
  if (!lawyer) return { name, detail: warn ? '已指派，账号已停用' : receiptText(e, today), warn };
  // 几个账号同名时，两处的名字都带账号名，名字相同就是同一个人
  if (!assignee || assignee.name === lawyer)
    return { name, detail: warn ? '经办，账号已停用' : '经办', warn };
  return { name, detail: `经办，指派给 ${assigneeName(assignee)}`, warn };
}

/** 指派记录里的一条怎么写 */
export function assignmentText({ before, assignee }: Assignment): string {
  if (!assignee) return `取消指派，原来是 ${before}`;
  return before ? `从 ${before} 改派给 ${assignee}` : `指派给 ${assignee}`;
}

/** 还没完成、却指派给了已停用账号的：没人看得到，要改派 */
export function needsReassign(entries: RegisterEntry[]): RegisterEntry[] {
  return entries.filter((e) => e.assignee?.active === false && UNFINISHED.includes(e.status));
}

// ── 筛选 ──────────────────────────────────────────────────────────────────────

export const looseText = (s: string) =>
  s
    .normalize('NFKC')
    .replace(/[\s\p{Cc}\p{Cf}]+/gu, '')
    .toLowerCase();

/** 按文字筛选：不计空格、看不见的字符、大小写、全角半角（与后端 register_match.normalize_key 一致） */
export function textMatches(value: string, query: string): boolean {
  return looseText(value).includes(looseText(query));
}

/** 本月以前收到的、还没完成的 */
export function earlierUnfinished(entries: RegisterEntry[], today: string): RegisterEntry[] {
  const first = `${today.slice(0, 7)}-01`;
  return entries.filter((e) => e.received_on < first && UNFINISHED.includes(e.status));
}

// ── 未关联登记的案件 ──────────────────────────────────────────────────────────

/** 案件 ref → 这些案件里同一合同编号的共几件；只列两件以上的，编号为空的不算 */
export function sameContractCounts(cases: RegisterCase[]): Map<string, number> {
  const byNo = new Map<string, string[]>();
  for (const { ref, contract_no } of cases) {
    const no = looseText(contract_no);
    if (no) byNo.set(no, [...(byNo.get(no) ?? []), ref]);
  }
  const repeated = [...byNo.values()].filter((refs) => refs.length > 1);
  return new Map(repeated.flatMap((refs) => refs.map((ref) => [ref, refs.length] as const)));
}

// ── 时间 ──────────────────────────────────────────────────────────────────────

export function daysSince(day: string, today: string): number {
  return Math.round((Date.parse(today) - Date.parse(day)) / 86_400_000);
}

/** 怎么称呼一条已有登记：同一天可能登记过几条，带上备注才分得清；备注也一样的，再带上被告名称 */
export function entryLabel(receivedOn: string, note: string, defendant?: string): string {
  const short = note.length > 20 ? `${note.slice(0, 20)}…` : note;
  const name = defendant ? `，被告：${defendant}` : '';
  return `${shortDay(receivedOn)}收到的那条（${short ? `备注：${short}` : '没有备注'}${name}）`;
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
  /** 表格里写的律师对不上账号（没有、同名或已停用）时，写的是什么：要管理员选；对得上或没写为空 */
  assignee_text: string | null;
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

/** 没登记过的默认新增，内容不同的默认更新（管理员可以改成不导入）；日期不同、或同一天登记过几条的必须自己选 */
export function defaultChoice(row: ImportRow): ImportChoice {
  if (row.kind === 'add') return { kind: 'add' };
  if (row.kind === 'update') return { kind: 'update', entryId: row.targets[0].entry_id };
  return row.kind === 'choose' ? null : { kind: 'skip' };
}

/** 导入时下拉框里的一项，all 是全部选项；用的是原来的备注和被告名称，不是表格里改过的 */
export function targetLabel(target: ImportTarget, all: ImportTarget[]): string {
  const before = (t: ImportTarget, label: string) => t.changes.find((c) => c.label === label)?.old;
  const byNote = (t: ImportTarget) =>
    entryLabel(t.received_on, before(t, '备注') ?? t.values.note);
  const alike = all.filter((t) => byNote(t) === byNote(target)).length > 1;
  const defendant = before(target, '被告名称') ?? target.values.defendant;
  const note = before(target, '备注') ?? target.values.note;
  return `更新 ${entryLabel(target.received_on, note, alike ? defendant : undefined)}`;
}

/** 选了更新的那条登记；不是更新时为空 */
export function chosenTarget(row: ImportRow, choice: ImportChoice): ImportTarget | undefined {
  if (choice?.kind !== 'update') return undefined;
  return row.targets.find((t) => t.entry_id === choice.entryId);
}

/** 行号 → 对不上账号的律师改选了谁；KEEP_ASSIGNEE 是不改，没选过的行不在里面 */
export type AssigneeChoices = Map<number, string>;
/** 新增的不指派，更新的保持原来的指派；账号名里没有冒号，不会与它相同 */
export const KEEP_ASSIGNEE = ':keep';

/** 这一行要导入，但表格里写的律师对不上账号，还没选 */
export function assigneeUndecided(row: ImportRow, choice: ImportChoice, assignees: AssigneeChoices) {
  return !!row.assignee_text && !!choice && choice.kind !== 'skip' && !assignees.has(row.row);
}

/** 选了新增的行会指派给谁，确认前要让管理员看到。更新的已列出「旧 → 新」，认不出的由管理员选，都返回空 */
export function newAssigneeText(
  row: ImportRow,
  choice: ImportChoice,
  lawyers: Lawyer[],
): string | null {
  if (choice?.kind !== 'add' || row.assignee_text) return null;
  const username = row.values?.assignee;
  if (!username) return '不指派';
  // 登记表是在这个账号开通前读取的，名单里还没有：显示账号名，不能当作没指派
  return lawyers.find((l) => l.username === username)?.name ?? username;
}

/** 还不能保存的行数：没选怎么处理，或没选指派给谁 */
export function undecidedRows(
  rows: ImportRow[],
  choices: Map<number, ImportChoice>,
  assignees: AssigneeChoices,
): number {
  return rows.filter((row) => {
    const choice = choices.get(row.row) ?? null;
    return (row.kind === 'choose' && !choice) || assigneeUndecided(row, choice, assignees);
  }).length;
}

export function importItems(
  rows: ImportRow[],
  choices: Map<number, ImportChoice>,
  assignees: AssigneeChoices,
): ImportItem[] {
  return rows.flatMap((row): ImportItem[] => {
    const choice = choices.get(row.row);
    if (!row.values || !choice) return [];
    const picked = row.assignee_text ? (assignees.get(row.row) ?? KEEP_ASSIGNEE) : KEEP_ASSIGNEE;
    const assign = (values: EntryValues): EntryValues =>
      picked === KEEP_ASSIGNEE ? values : { ...values, assignee: picked };
    if (choice.kind === 'add') return [{ values: assign(row.values) }];
    const target = chosenTarget(row, choice);
    if (!target) return [];
    const values = assign(target.values);
    // 只有律师名字对不上、又选了保持原来的指派：没有要改的，不算更新
    const nothing = !target.changes.length && values.assignee === target.values.assignee;
    if (row.assignee_text && nothing) return [];
    return [{ values, entry_id: target.entry_id, version: target.version }];
  });
}
