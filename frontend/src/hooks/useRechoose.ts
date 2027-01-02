// 改选本案合同的页面状态（#640）：打开着没有、选了什么，以及提交和没受理的原因。放在工作台一级，切换页面回来还在。
// 记着是在哪一次载入的案件上打开的：案件重新载入、转到进度页后自动关掉，不会拿旧的选项去提交
import { useState } from 'react';
import type { useComplaintFlow } from '@/hooks/useComplaintFlow';
import { toDraft, toNewAnswer, type ContractDraft } from '@/lib/contract-choice';
import type { LeaveRisk } from '@/lib/opened-case';
import { canRetryLater, rechooseContract } from '@/lib/supplement-api';
import { submitAfterSaving } from '@/lib/supplement-submit';

export type Rechoose = ReturnType<typeof useRechoose>;

interface Refusal {
  tone: 'warning' | 'error' | 'info';
  reason: string;
  /** 不用改什么，稍后再点就行 */
  canRetry?: boolean;
}

interface Page {
  caseSeq: number;
  draft: ContractDraft;
  starting: boolean;
  refusal: Refusal | null;
}

interface RechooseOptions {
  flow: ReturnType<typeof useComplaintFlow>;
  /** 受理了：律师离开了也要在结束时提醒 */
  onAnalyzing: (runId: string) => void;
  /** 没成功或没收到答复，要向服务器核对到底开始了没有 */
  onUnsure: () => void;
  confirmDiscard: (risk: LeaveRisk) => Promise<boolean>;
}

export function useRechoose({ flow, onAnalyzing, onUnsure, confirmDiscard }: RechooseOptions) {
  const [page, setPage] = useState<Page | null>(null);
  const { caseSeq, caseState, step } = flow;
  const visible = page !== null && page.caseSeq === caseSeq && step === 'review';
  /** 提交途中可能已经换了一页，旧的结果不写进新的 */
  const update = (next: Partial<Page>) =>
    setPage((p) => (p && p.caseSeq === caseSeq ? { ...p, ...next } : p));

  const start = async () => {
    if (!visible || !caseState?.contract_choice) return;
    const { contract_choice: current, contract_options: contracts = [] } = caseState;
    const result = toNewAnswer(page.draft, contracts, current);
    if ('error' in result) return update({ refusal: { tone: 'error', reason: result.error } });
    if ('same' in result) return update({ refusal: { tone: 'info', reason: result.same } });
    const { answer } = result;
    const { run_id: runId } = caseState;
    const pageId = flow.pageId();
    const isCurrent = () => flow.pageId() === pageId;
    update({ starting: true, refusal: null });
    try {
      const outcome = await submitAfterSaving(
        { settle: flow.settle, confirmDiscard, version: flow.currentVersion, isCurrent },
        async (version) => {
          await rechooseContract(runId, version, answer);
          return { type: 'started' };
        },
      );
      if (outcome.type === 'started') {
        onAnalyzing(runId);
        flow.showRestarted(runId, true);
      } else if (!isCurrent()) {
        // 存修改时发现案件在别处改过，已换成最新内容：说明这次改选没有提交
        if (flow.openedId() === runId) flow.addConflict({ kind: 'rechoose' });
      } else if (outcome.type === 'changed') {
        onUnsure(); // 可能正在分析，离开后也要提醒
        flow.loadCase(outcome.latest, { kind: 'rechoose' });
      }
      update({ starting: false });
    } catch (err) {
      onUnsure();
      const reason = err instanceof Error ? err.message : '没能重新分析，请重试';
      update({ starting: false, refusal: { tone: 'warning', reason, canRetry: canRetryLater(err) } });
    }
  };

  return {
    visible,
    draft: page?.draft ?? { choice: null, roles: {} },
    starting: page?.starting ?? false,
    refusal: page?.refusal ?? null,
    /** 改了选择，上次没受理的原因就不再显示 */
    change: (draft: ContractDraft) => update({ draft, refusal: null }),
    start,
    enter: () => {
      const choice = caseState?.contract_choice;
      if (choice) setPage({ caseSeq, draft: toDraft(choice), starting: false, refusal: null });
    },
    close: () => setPage(null),
  };
}
