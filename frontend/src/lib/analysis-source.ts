// 进度页在等哪一次分析、怎么等到它的结果
import { fetchAnalyzeResult, fetchCase, fetchCaseProgress } from './api';
import type { CaseState, LlmProgress } from './types';

/** case 已受理的案件，supplementing 是这次因补充材料（或改选本案合同）而分析；key 升级前发起的，标签页里只记着请求编号 */
export type AnalysisSource =
  | { kind: 'case'; runId: string; supplementing?: boolean }
  | { kind: 'key'; analyzeKey: string };

/** 查进度的间隔（毫秒） */
export const POLL_MS = 1000;

const pause = () => new Promise<void>((resolve) => setTimeout(resolve, POLL_MS));

/** 等到分析结束，取回案件；靠轮询得知跑完没有，顺带报告进度（这次没查到为 null） */
export async function waitForCase(
  source: AnalysisSource,
  signal: AbortSignal,
  onProgress: (p: LlmProgress | null) => void,
): Promise<CaseState> {
  if (source.kind === 'key') return fetchAnalyzeResult(source.analyzeKey, signal);
  while (!signal.aborted) {
    const p = await fetchCaseProgress(source.runId, signal);
    if (p?.active === false) break;
    if (!signal.aborted) onProgress(p);
    await pause();
  }
  return fetchCase(source.runId, signal);
}

/** 等的这次没成功（补充材料、改选本案合同的，案件仍是之前的样子）。回答断点不清掉 supplement_failed，不能只看它（#625） */
export function endedInFailure(source: AnalysisSource, result: CaseState): boolean {
  if (result.status === 'failed') return true;
  const supplementing = source.kind === 'case' && source.supplementing;
  return Boolean(supplementing && result.supplement_failed);
}
