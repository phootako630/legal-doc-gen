// 「分给我的起诉要求」（#413）的口径：管理员指派给本人的登记，怎么排、状态怎么写、哪些还没开始
import { STATUS_LABEL, STATUS_ORDER, UNFINISHED, type RegisterStatus } from './register';

/** 本人能看到的几项；备注、是谁办理的、别人的登记都不在内 */
export interface MyEntry {
  id: string;
  defendant: string;
  contract_no: string;
  /** 收到邮件日期，2026-12-23 */
  received_on: string;
  status: RegisterStatus;
  started_at: number | null;
  generated_at: number | null;
  /** 收到超过 OVERDUE_DAYS 天仍没开始 */
  overdue: boolean;
  /** 对上的案件是其他律师办理的 */
  by_other: boolean;
  /** 要本人点「已收到」，让管理员知道看到了 */
  awaiting_receipt: boolean;
}

export interface MyEntries {
  today: string;
  entries: MyEntry[];
  /** false：有案件的最新情况没读出来，状态可能不是最新的 */
  synced: boolean;
}

/** 「请核对」要管理员来办，律师这里写明在等谁；其余与起诉登记表一致 */
export function myStatusLabel(status: RegisterStatus): string {
  return status === 'check' ? '等管理员核对' : STATUS_LABEL[status];
}

/** 没完成的：还没开始的在最前，同一状态先收到的在前；做完的：最近收到的在前 */
export function splitEntries(entries: MyEntry[]): { unfinished: MyEntry[]; finished: MyEntry[] } {
  const byDay = (a: MyEntry, b: MyEntry) => a.received_on.localeCompare(b.received_on);
  const byStatus = (a: MyEntry, b: MyEntry) =>
    STATUS_ORDER.indexOf(a.status) - STATUS_ORDER.indexOf(b.status);
  return {
    unfinished: entries
      .filter((e) => UNFINISHED.includes(e.status))
      .sort((a, b) => byStatus(a, b) || byDay(a, b)),
    finished: entries.filter((e) => !UNFINISHED.includes(e.status)).sort((a, b) => byDay(b, a)),
  };
}

/** 还没开始的件数，与其中收到超过 OVERDUE_DAYS 天的件数 */
export function waitingCount(entries: MyEntry[]): { count: number; overdue: number } {
  return {
    count: entries.filter((e) => e.status === 'not_started').length,
    overdue: entries.filter((e) => e.overdue).length,
  };
}
