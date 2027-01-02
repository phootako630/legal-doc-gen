// 载入最新内容后要向律师说明什么：哪些修改没存上；断点作答没被接受时，这次的选择有没有生效。
// 作答被拒不等于没生效：可能是自己上一次提交已经执行、只是响应丢了。所以记下这次的选择，等有了结果再对照。
import { lostEdits, type Edits, type SaveState } from './auto-save';
import { answerText, CONTRACT_CHOICE_KEY } from './contract-choice';
import type { CaseState, ContractAnswer, Decisions, FieldValue } from './types';

/** 一次没被接受的断点作答：提交时的版本与各字段的选择（留空为 null） */
export interface SubmittedAnswer {
  version: number;
  decisions: Decisions;
}

/**
 * edits 修改没存上；answered 断点已经回答过，这次有选择没生效；waiting 上一次回答还在处理；retry 上一次回答没处理成功，要重新选；
 * supplement 案件已经在重新分析，这次补充材料没有提交；rechoose 案件变过，这次改选本案合同没有提交 */
export type ConflictNotice =
  | { kind: 'edits' | 'answered'; lost: Edits }
  | { kind: 'waiting'; submitted: SubmittedAnswer }
  | { kind: 'retry' }
  | { kind: 'supplement' | 'rechoose' };

/** 列出了没存上、没生效的内容的说明 */
export type LostNotice = Extract<ConflictNotice, { lost: Edits }>;

/** 律师还没处理的「没存上」：内容只剩说明里这一份，离开就再也看不到了 */
export function unresolvedLost(notices: ConflictNotice[]): LostNotice[] {
  return notices.filter((n): n is LostNotice => 'lost' in n && Object.keys(n.lost).length > 0);
}

/** 不是保存、也不是作答时发现案件在别处改过：换成最新内容前，列出页面上还没存上的修改；都在最新内容里的不用说明 */
export function reloadNotice(save: SaveState | null, latest: CaseState): ConflictNotice | undefined {
  const lost = save ? lostEdits(save, latest.edits) : {};
  return Object.keys(lost).length > 0 ? { kind: 'edits', lost } : undefined;
}

/** 律师重新填了说明里列的字段（填成什么都算）：这一项不用再说，全部填过整条去掉 */
export function noticesAfterEdit(
  notices: ConflictNotice[],
  before: Decisions,
  after: Decisions,
): ConflictNotice[] {
  return notices.flatMap((n): ConflictNotice[] => {
    if (!('lost' in n)) return [n];
    const listed = Object.entries(n.lost);
    const left = listed.filter(([key]) => before[key] === after[key]);
    if (left.length === listed.length) return [n]; // 没填到，或本来就没列内容
    return left.length > 0 ? [{ ...n, lost: Object.fromEntries(left) }] : [];
  });
}

const asText = (value: unknown) =>
  value !== null && typeof value === 'object'
    ? answerText(value as ContractAnswer)
    : String(value ?? '').trim();

/** 对照最新内容，这次作答要说明什么；采用的正是律师选的就不用说明 */
export function answerNotice(submitted: SubmittedAnswer, latest: CaseState): ConflictNotice | null {
  if (latest.status === 'analyzing') return { kind: 'waiting', submitted };
  // 处理成功版本才加一，仍在问同一个问题就是没处理成功。问题已经换了、版本却没来得及加一的，按实际结果对照
  const asked = latest.pending?.field_keys ?? [];
  if (latest.version === submitted.version && asked.some((key) => key in submitted.decisions)) {
    return { kind: 'retry' };
  }
  const fields = latest.extracted_fields as unknown as Record<string, FieldValue | undefined>;
  // 本案是哪份合同不是一栏字段，实际采用的另有一项
  const adopted = (key: string) =>
    key === CONTRACT_CHOICE_KEY ? latest.contract_choice : (latest.edits[key] ?? fields[key]?.value);
  const lost = Object.entries(submitted.decisions)
    .map(([key, chosen]) => [key, asText(chosen)])
    .filter(([key, chosen]) => chosen !== asText(adopted(key)));
  return lost.length > 0 ? { kind: 'answered', lost: Object.fromEntries(lost) } : null;
}

/**
 * 同一个案件重新载入后留哪些说明：没存上的修改、没生效的选择、没提交的补充材料和改选，律师点「知道了」之前一直留着，同一种的合并成一条；
 * 等结果的那条这时就能对照了；请律师重新选择的，重新选过就不再需要。
 */
export function noticesAfterLoad(
  current: ConflictNotice[],
  latest: CaseState,
  added: ConflictNotice | null = null,
): ConflictNotice[] {
  const waiting = current.find((n) => n.kind === 'waiting');
  const next = added ?? (waiting ? answerNotice(waiting.submitted, latest) : null);
  const kept = current.filter((n) => 'lost' in n || n.kind === 'supplement' || n.kind === 'rechoose');
  if (!next) return kept;
  const same = kept.find((n) => n.kind === next.kind);
  if (!same) return [...kept, next];
  if (!('lost' in next)) return kept;
  return kept.map((n) =>
    n === same && 'lost' in n ? { ...next, lost: { ...n.lost, ...next.lost } } : n,
  );
}
