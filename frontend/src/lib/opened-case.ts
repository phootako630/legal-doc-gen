// 离开、替换页面上打开的案件（#359）：离开会丢什么、等修改存完再走、打开另一个案件前先问律师。
// 等保存、等律师回答的途中，页面上的案件可能已换成最新内容，所以每一步都重新取 current()，不沿用等之前的。
import { losesEdits, type AutoSave } from './auto-save';
import { unresolvedLost, type ConflictNotice, type LostNotice } from './conflict-notice';
import type { CaseState } from './types';

/** 页面上打开的案件：编号、保存、说明是一体的，只整个替换，不会出现一个案件的修改配着另一个的编号 */
export interface OpenedCase {
  runId: string;
  saver: Pick<AutoSave, 'state' | 'flush'>;
  notices: ConflictNotice[];
}

/** 离开当前案件会丢什么：edits 有修改没存上；lost 在别处改过，没生效的内容只列在说明里，律师还没处理 */
export type LeaveRisk = { reason: 'edits' } | { reason: 'lost'; notices: LostNotice[] };

/** 此刻离开会丢什么，不等保存 */
export function leaveRisk(opened: OpenedCase | null): LeaveRisk | null {
  if (!opened) return null;
  if (losesEdits(opened.saver.state())) return { reason: 'edits' };
  const lost = unresolvedLost(opened.notices);
  return lost.length > 0 ? { reason: 'lost', notices: lost } : null;
}

interface SettleOptions {
  current: () => OpenedCase | null;
  /** 收下正在输入的内容（会同步交给 saver） */
  collectDraft: () => void;
  /** 已经不离开了：停下，再收下正在输入的会打断律师 */
  cancelled: () => boolean;
}

/**
 * 存完修改，返回还有什么会丢，null 表示可以离开。
 * 等保存时律师还能接着改，保存也可能因别处改过而载入最新内容，所以每存完一次都重新看。
 */
export async function settleOpened(options: SettleOptions): Promise<LeaveRisk | null> {
  const { current, collectDraft, cancelled } = options;
  for (;;) {
    if (cancelled()) return null;
    collectDraft();
    const opened = current();
    const risk = leaveRisk(opened);
    if (risk?.reason !== 'edits' || !opened) return risk;
    const stored = await opened.saver.flush();
    // 没存上而 saver 没换：真的存不上；换了是载入了最新内容，再看一遍
    if (!stored && current()?.saver === opened.saver) return leaveRisk(current());
  }
}

interface ReplaceOptions {
  /** 要打开的案件 */
  id: string;
  current: () => OpenedCase | null;
  /** 等修改存完，返回还有什么会丢（settleOpened） */
  settle: () => Promise<LeaveRisk | null>;
  /** 原来的案件有内容会丢时问律师，返回是否放弃 */
  confirmDiscard: (risk: LeaveRisk) => Promise<boolean>;
  fetchCase: (id: string) => Promise<CaseState>;
  /** 又点了别的案件，或离开了列表页 */
  cancelled: () => boolean;
}

/** open 载入取回的案件；kept 就是页面上这个、还有修改没存上，留着接着重试；left 不打开了，页面不动 */
export type ReplaceOutcome = { type: 'open'; caseState: CaseState } | { type: 'kept' } | { type: 'left' };

/**
 * 用另一个案件换掉页面上的，取不到时抛中文错误。
 * 每等一步都核对是否已取消；打开的就是页面上这个时内容还在，不用问；律师答应放弃后不再问第二次。
 */
export async function replaceOpened(options: ReplaceOptions): Promise<ReplaceOutcome> {
  const { id, current, settle, confirmDiscard, fetchCase, cancelled } = options;
  let discarded = false;
  const mayReplace = async () => {
    const risk = discarded ? null : await settle();
    if (cancelled()) return false;
    if (!risk || current()?.runId === id) return true;
    discarded = await confirmDiscard(risk);
    return discarded && !cancelled();
  };
  if (!(await mayReplace())) return { type: 'left' };
  if (current()?.runId === id && leaveRisk(current())?.reason === 'edits') return { type: 'kept' };
  const caseState = await fetchCase(id);
  // 取案件要等一会儿，期间可能又有修改：载入前再看一次
  if (!(await mayReplace())) return { type: 'left' };
  return { type: 'open', caseState };
}
