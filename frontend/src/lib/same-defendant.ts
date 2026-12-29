// 同一被告有几条登记（#439）：哪几条、归不归不同律师、提示怎么写。登记表、登记弹窗、律师的「分给我的起诉要求」共用。
// 只比传进来的登记：管理员传整张表（不是筛选后的），律师只传分给本人的，看不出别人那里还有。
// 与「请核对」无关：那里比的是登记与案件
import {
  looseText,
  personOf,
  UNFINISHED,
  type RegisterEntry,
  type RegisterStatus,
} from './register';

interface Comparable {
  id: string;
  defendant: string;
  received_on: string;
  status: RegisterStatus;
}

/** 同一被告的全部登记，含点开的那条；各按收到日期从近到远 */
export interface DefendantGroup<T> {
  entry: T;
  unfinished: T[];
  finished: T[];
}

export interface DefendantIndex<T> {
  /** 这个被告没完成的登记，except 那条不算；还没填名称的没有 */
  unfinishedOf: (defendant: string, except?: string) => T[];
  /** 这一条要提示的另外几条：自己和它们都没完成才算 */
  unfinishedOthers: (entry: T) => T[];
  /** 点开这一条的提示看到的；登记已删除、或不用再提示的为空 */
  groupOf: (id: string) => DefendantGroup<T> | null;
}

/** 名称要完全一致（不计空格、大小写、全角半角）：分公司、写错字的不算，宁可漏提示，不误认成同一家 */
export function defendantIndex<T extends Comparable>(entries: T[]): DefendantIndex<T> {
  const byName = new Map<string, T[]>();
  for (const e of [...entries].sort((a, b) => b.received_on.localeCompare(a.received_on))) {
    const name = looseText(e.defendant);
    if (name) byName.set(name, [...(byName.get(name) ?? []), e]);
  }
  const isUnfinished = (e: T) => UNFINISHED.includes(e.status);
  const sameName = (defendant: string) => byName.get(looseText(defendant)) ?? [];
  const unfinishedOf = (defendant: string, except?: string) =>
    sameName(defendant).filter((e) => isUnfinished(e) && e.id !== except);
  const unfinishedOthers = (entry: T) =>
    isUnfinished(entry) ? unfinishedOf(entry.defendant, entry.id) : [];
  const groupOf = (id: string) => {
    const entry = entries.find((e) => e.id === id);
    if (!entry || !unfinishedOthers(entry).length) return null;
    const all = sameName(entry.defendant);
    return {
      entry,
      unfinished: all.filter(isUnfinished),
      finished: all.filter((e) => !isUnfinished(e)),
    };
  };
  return { unfinishedOf, unfinishedOthers, groupOf };
}

/** 归两位以上律师时是哪几位，否则为空；没指派的不算一位 */
export function differentLawyers(entries: RegisterEntry[]): string[] {
  const names = new Set(entries.map(personOf).filter((name) => name !== null));
  return names.size > 1 ? [...names] : [];
}

const LISTED = 3;

/** 最多列几条，其余只写还有几件 */
function listed(items: string[]): string {
  const more = items.length - LISTED;
  return items.slice(0, LISTED).join('、') + (more > 0 ? ` 等 ${items.length} 件` : '');
}

/** 只提醒，不替律师下结论 */
const mayMerge = (who: '律师' | '您') => `可能需要合并起诉，请${who}确认`;

/** 点开后的说明：这个被告有几条没完成的 */
export function groupHint({ entry, unfinished }: DefendantGroup<RegisterEntry>): string {
  return `${entry.defendant}有 ${unfinished.length} 条没完成的登记，${mayMerge('律师')}。`;
}

/** 经办和指派可以不是同一个人，写明是哪一种 */
function roleText(e: RegisterEntry): string {
  const name = personOf(e);
  return name ? `${e.lawyer ? '经办' : '指派'}：${name}` : '没指派';
}

/** 填写登记时的提示：已有哪几条没完成的、归谁；inBatch 是批量登记时，这一批里同一被告的另外几条是第几条 */
export function fillingHint(unfinished: RegisterEntry[], inBatch: number[] = []): string | null {
  const parts: string[] = [];
  if (unfinished.length) {
    const items = listed(unfinished.map((e) => `${e.contract_no}（${roleText(e)}）`));
    parts.push(`已有没完成的登记：${items}`);
  }
  if (inBatch.length) {
    const items = listed(inBatch.map((n) => `第 ${n} 条`));
    parts.push(`在这一批里还有${items}`);
  }
  if (!parts.length) return null;
  return `同一被告${parts.join('；')}。${mayMerge('律师')}；不影响保存。`;
}

/** 律师看到的提示：只说分给他本人的 */
export function ownHint(unfinished: { contract_no: string }[]): string {
  const items = listed(unfinished.map((e) => e.contract_no));
  const count = `同一被告另有 ${unfinished.length} 件`;
  return `分给您的起诉要求里，${count}：${items}。${mayMerge('您')}。`;
}
