// 提交补充材料（#598）、改选本案合同（#640）：先把审核页的修改存完，再用最新的版本提交。重新分析后系统会按律师的修改
// 决定保留什么、提示什么，有修改没存上就不提交，免得丢掉。补充材料提交时没列出的会被删掉，所以发送之前再读一次列表，
// 和律师看到的不同就不提交；读完到受理之间又变了的，由后端拒绝
import { CaseChangedError } from './api';
import type { LeaveRisk } from './opened-case';
import type { CaseMaterial, CaseMaterials, CaseState } from './types';

export interface AfterSaving {
  /** 存完修改，返回还有什么会丢（settleOpened） */
  settle: () => Promise<LeaveRisk | null>;
  /** 有没生效的内容、转到进度页后不再显示时问律师，返回是否仍要提交 */
  confirmDiscard: (risk: LeaveRisk) => Promise<boolean>;
  /** 页面上的案件此刻的版本：等保存的途中会变，存完再取。案件已关掉的为 null */
  version: () => number | null;
  /** 律师没有离开这一页 */
  isCurrent: () => boolean;
}

interface SubmitOptions extends AfterSaving {
  /** 律师点提交时看到的已有材料 */
  listed: CaseMaterial[];
  /** 重新读取已有材料 */
  fetchList: () => Promise<CaseMaterials>;
  send: (version: number) => Promise<void>;
}

/** started 已受理；changed 在别处改过或正在分析，没有提交；left 律师离开了、或不提交了 */
export type SaveOutcome =
  | { type: 'started' }
  | { type: 'changed'; latest: CaseState }
  | { type: 'left' };

/** relisted 已有的材料和律师看到的不同，没有提交 */
export type SubmitOutcome = SaveOutcome | { type: 'relisted'; list: CaseMaterials };

const sameMaterials = (a: CaseMaterial[], b: CaseMaterial[]) => JSON.stringify(a) === JSON.stringify(b);

/** 存完修改，用存完之后的版本提交。没存上、没受理时抛中文原因 */
export async function submitAfterSaving<T = never>(
  { settle, confirmDiscard, version, isCurrent }: AfterSaving,
  submit: (version: number) => Promise<T | { type: 'started' } | { type: 'left' }>,
): Promise<T | SaveOutcome> {
  const risk = await settle();
  if (risk?.reason === 'edits') throw new Error('有修改还没存上，暂时没有重新分析，请稍后再试');
  if (!isCurrent()) return { type: 'left' };
  if (risk && !(await confirmDiscard(risk))) return { type: 'left' };
  const seen = version();
  if (seen === null || !isCurrent()) return { type: 'left' };
  try {
    return await submit(seen);
  } catch (err) {
    if (err instanceof CaseChangedError) return { type: 'changed', latest: err.latest };
    throw err;
  }
}

/** 提交补充材料。没存上、没读到列表、没受理时抛中文原因 */
export async function submitSaved(options: SubmitOptions): Promise<SubmitOutcome> {
  const { isCurrent, listed, fetchList, send } = options;
  return submitAfterSaving<SubmitOutcome>(options, async (seen) => {
    const list = await fetchList();
    if (!isCurrent()) return { type: 'left' };
    // 只比版本不够：别处的补充没有分析成功时，加的材料留在案件里，版本不变。版本不同的照常提交，由后端拒绝并交出最新的案件
    if (list.version === seen && !sameMaterials(list.materials, listed)) return { type: 'relisted', list };
    await send(seen);
    return { type: 'started' };
  });
}
