// 起诉登记表的筛选口径：看哪段时间收到的、哪种状态、哪位律师，以及各状态的件数。只算结果，不管显示
import {
  assigneeName,
  earlierUnfinished,
  needsReassign,
  STATUS_LABEL,
  textMatches,
  type RegisterEntry,
  type RegisterStatus,
} from './register';

/** 看哪些：某几个月收到的（2026-12，两头都算）、全部、以前月份没完成的、指派给已停用账号要改派的 */
export type Period =
  | { kind: 'months'; from: string; to: string }
  | { kind: 'all' }
  | { kind: 'earlier' }
  | { kind: 'reassign' };

export type StatusTab = 'all' | 'not_started' | 'check' | 'in_progress' | 'expired' | 'done';

/** 状态筛选，按显示顺序；已生成、未用系统，已完成、不用处理都不用再管，合成「已完成」 */
export const STATUS_TABS: { key: StatusTab; label: string; statuses: RegisterStatus[] | null }[] = [
  { key: 'all', label: '全部', statuses: null },
  { key: 'not_started', label: STATUS_LABEL.not_started, statuses: ['not_started'] },
  { key: 'check', label: STATUS_LABEL.check, statuses: ['check'] },
  { key: 'in_progress', label: STATUS_LABEL.in_progress, statuses: ['in_progress'] },
  { key: 'expired', label: STATUS_LABEL.expired, statuses: ['expired'] },
  { key: 'done', label: '已完成', statuses: ['generated', 'external', 'ignored'] },
];

/** 状态筛选里的一项，写着件数 */
export interface StatusCount {
  key: StatusTab;
  label: string;
  count: number;
}

/** 律师下拉框的特殊选项；姓名里没有冒号，不会与它们相同 */
export const ANYONE = '';
export const NOT_ASSIGNED = ':none';
/** 指派了，那位律师还没点「已收到」 */
export const NOT_CONFIRMED = ':unconfirmed';

export interface RegisterFilters {
  period: Period;
  tab: StatusTab;
  /** 被告、合同编号、项目、备注里包含的文字 */
  query: string;
  /** 指派律师或经办律师的名字，或 ANYONE、NOT_ASSIGNED、NOT_CONFIRMED */
  person: string;
}

// ── 月份 ──────────────────────────────────────────────────────────────────────

export const monthOfDay = (day: string) => day.slice(0, 7);

export const oneMonth = (month: string): Period => ({ kind: 'months', from: month, to: month });

/** 两个月之间，两头都算，先点哪个都行 */
export const monthsBetween = (a: string, b: string): Period =>
  a <= b ? { kind: 'months', from: a, to: b } : { kind: 'months', from: b, to: a };

/** 前后第 n 个月：2026-01 往前 1 个月是 2025-12 */
export function shiftMonth(month: string, n: number): string {
  const [y, m] = month.split('-').map(Number);
  return new Date(Date.UTC(y, m - 1 + n, 1)).toISOString().slice(0, 7);
}

/** 只看一个月时返回那个月，否则为空 */
export function singleMonth(period: Period): string | null {
  return period.kind === 'months' && period.from === period.to ? period.from : null;
}

/** 月份选择器左边的快捷选项 */
export function periodPresets(currentMonth: string): { label: string; period: Period }[] {
  const last = shiftMonth(currentMonth, -1);
  const until = (from: string): Period => ({ kind: 'months', from, to: currentMonth });
  return [
    { label: '本月', period: oneMonth(currentMonth) },
    { label: '上月', period: oneMonth(last) },
    { label: '近 3 个月', period: until(shiftMonth(currentMonth, -2)) },
    { label: '今年', period: until(`${currentMonth.slice(0, 4)}-01`) },
    { label: '全部月份', period: { kind: 'all' } },
  ];
}

export function samePeriod(a: Period, b: Period): boolean {
  if (a.kind !== 'months' || b.kind !== 'months') return a.kind === b.kind;
  return a.from === b.from && a.to === b.to;
}

/** 「2026年12月」「2026年10–12月」「2025年11月–2026年1月」 */
export function periodLabel(period: Period): string {
  if (period.kind === 'all') return '全部月份';
  if (period.kind === 'earlier') return '以前月份没完成的';
  if (period.kind === 'reassign') return '要改派的';
  const [y1, m1] = period.from.split('-').map(Number);
  const [y2, m2] = period.to.split('-').map(Number);
  if (period.from === period.to) return `${y1}年${m1}月`;
  return y1 === y2 ? `${y1}年${m1}–${m2}月` : `${y1}年${m1}月–${y2}年${m2}月`;
}

/** 每个月收到几件，月份选择器里显示 */
export function countByMonth(entries: RegisterEntry[]): Map<string, number> {
  const counts = new Map<string, number>();
  for (const { received_on } of entries) {
    const month = monthOfDay(received_on);
    counts.set(month, (counts.get(month) ?? 0) + 1);
  }
  return counts;
}

/** 这一天收到的在不在所选月份里；没按月份看的，不能只凭日期判断，返回 true */
export function coversDay(period: Period, day: string): boolean {
  if (period.kind !== 'months') return true;
  const month = monthOfDay(day);
  return month >= period.from && month <= period.to;
}

// ── 筛选 ──────────────────────────────────────────────────────────────────────

/** 默认只看当月收到的 */
export function defaultFilters(today: string): RegisterFilters {
  return { period: oneMonth(monthOfDay(today)), tab: 'all', query: '', person: ANYONE };
}

/** 月份以外还有没有筛选条件 */
export const isNarrowed = ({ tab, query, person }: RegisterFilters) =>
  tab !== 'all' || query.trim() !== '' || person !== ANYONE;

/** 一条都没有时怎么说：是被筛掉了，还是这段时间没有登记。不说没收到：可能是漏登 */
export function emptyTitle(filters: RegisterFilters): string {
  if (isNarrowed(filters)) return '没有符合条件的登记';
  const { period } = filters;
  if (period.kind === 'months') return `${periodLabel(period)}没有登记`;
  return period.kind === 'all' ? '还没有登记' : `没有${periodLabel(period)}登记了`;
}

function inPeriod(entries: RegisterEntry[], period: Period, today: string): RegisterEntry[] {
  if (period.kind === 'earlier') return earlierUnfinished(entries, today);
  if (period.kind === 'reassign') return needsReassign(entries);
  return entries.filter((e) => coversDay(period, e.received_on));
}

function hasPerson(e: RegisterEntry, person: string): boolean {
  if (person === ANYONE) return true;
  if (person === NOT_ASSIGNED) return !e.assignee;
  if (person === NOT_CONFIRMED) return e.awaiting_receipt;
  return e.assignee?.name === person || e.lawyer === person;
}

// 逐项比对，不拼成一串：拼起来会跨着两项命中
const hasText = (e: RegisterEntry, query: string) =>
  [e.defendant, e.contract_no, e.project_site ?? '', e.note].some((v) => textMatches(v, query));

const inTab = (tab: StatusTab) => {
  const statuses = STATUS_TABS.find((t) => t.key === tab)?.statuses;
  return (e: RegisterEntry) => !statuses || statuses.includes(e.status);
};

/** 要显示的登记，以及其他条件不变时各状态有几件 */
export function applyFilters(entries: RegisterEntry[], filters: RegisterFilters, today: string) {
  const { period, tab, query, person } = filters;
  const pool = inPeriod(entries, period, today).filter(
    (e) => hasText(e, query) && hasPerson(e, person),
  );
  const tabs: StatusCount[] = STATUS_TABS.map(({ key, label }) => ({
    key,
    label,
    count: pool.filter(inTab(key)).length,
  }));
  return { shown: pool.filter(inTab(tab)), tabs };
}

/** 要在表格里看到这一条时用的筛选：现在看得到的不变，看不到的换到收到它的那个月、清掉其他条件 */
export function filtersToShow(
  entry: RegisterEntry,
  entries: RegisterEntry[],
  filters: RegisterFilters,
  today: string,
): RegisterFilters {
  if (applyFilters(entries, filters, today).shown.some((e) => e.id === entry.id)) return filters;
  return { ...defaultFilters(today), period: oneMonth(monthOfDay(entry.received_on)) };
}

/**
 * 律师下拉框的选项：登记表里出现过的指派律师、经办律师，每个名字一项。正选着的人已经不在表里时（刚改派完）仍列出，
 * 否则下拉框显示的和实际筛选的对不上
 */
export function personOptions(
  entries: RegisterEntry[],
  chosen: string,
): { value: string; label: string }[] {
  const labels = new Map<string, string>();
  for (const { lawyer } of entries) if (lawyer) labels.set(lawyer, lawyer);
  for (const { assignee } of entries) if (assignee) labels.set(assignee.name, assigneeName(assignee));
  const special = [ANYONE, NOT_ASSIGNED, NOT_CONFIRMED].includes(chosen);
  if (!special && !labels.has(chosen)) labels.set(chosen, chosen);
  const people = [...labels]
    .map(([value, label]) => ({ value, label }))
    .sort((a, b) => a.label.localeCompare(b.label, 'zh'));
  return [
    { value: ANYONE, label: '所有律师' },
    ...people,
    { value: NOT_ASSIGNED, label: '（没指派）' },
    { value: NOT_CONFIRMED, label: '（没确认）' },
  ];
}
