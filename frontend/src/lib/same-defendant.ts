// 同一被告有几条登记（#439）：哪几条、归不归不同律师、提示怎么写。登记表、登记弹窗、律师的「分给我的起诉要求」共用。
// 只比传进来的登记：管理员传整张表（不是筛选后的），律师只传分给本人的，看不出别人那里还有。
// 与「请核对」无关：那里比的是登记与案件
import { looseText, UNFINISHED, type RegisterEntry, type RegisterStatus } from './register';

interface Comparable {
  id: string;
  defendant: string;
  received_on: string;
  status: RegisterStatus;
}

/** 同一被告的其他登记，各按收到日期从近到远 */
export interface SameDefendant<T> {
  unfinished: T[];
  finished: T[];
}

export interface DefendantIndex<T> {
  /** 被告名称一致的登记，except 那条不算；还没填名称的没有 */
  find: (defendant: string, except?: string) => SameDefendant<T>;
  /** 这一条要不要提示：自己没完成、另外也有没完成的才返回，否则为空 */
  hint: (entry: T) => SameDefendant<T> | null;
}

/** 名称要完全一致（不计空格、大小写、全角半角）：分公司、写错字的不算，宁可漏提示，不误认成同一家 */
export function defendantIndex<T extends Comparable>(entries: T[]): DefendantIndex<T> {
  const byName = new Map<string, T[]>();
  for (const e of [...entries].sort((a, b) => b.received_on.localeCompare(a.received_on))) {
    const name = looseText(e.defendant);
    byName.set(name, [...(byName.get(name) ?? []), e]);
  }
  const isUnfinished = (e: T) => UNFINISHED.includes(e.status);
  const find = (defendant: string, except?: string): SameDefendant<T> => {
    const name = looseText(defendant);
    const others = name ? (byName.get(name) ?? []).filter((e) => e.id !== except) : [];
    return {
      unfinished: others.filter(isUnfinished),
      finished: others.filter((e) => !isUnfinished(e)),
    };
  };
  const hint = (entry: T) => {
    if (!isUnfinished(entry)) return null;
    const others = find(entry.defendant, entry.id);
    return others.unfinished.length ? others : null;
  };
  return { find, hint };
}

/** 这条归谁：有人办了的是经办律师，没有的是指派律师，都没有为空。几个账号同名时名字已带账号名 */
const personOf = (e: RegisterEntry) => e.lawyer ?? e.assignee?.name ?? null;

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

/** 填写登记时的提示：已有哪几条没完成的、归谁 */
export function fillingHint(unfinished: RegisterEntry[]): string | null {
  if (!unfinished.length) return null;
  const items = unfinished.map((e) => `${e.contract_no}（${personOf(e) ?? '没指派'}）`);
  return `同一被告已有没完成的登记：${listed(items)}。可能需要合并起诉，请律师确认；不影响保存。`;
}

/** 律师看到的提示：只说分给他本人的 */
export function ownHint(unfinished: { contract_no: string }[]): string {
  const items = listed(unfinished.map((e) => e.contract_no));
  return `分给您的起诉要求里，同一被告另有 ${unfinished.length} 件：${items}。可能需要合并起诉，请您确认。`;
}
