// 审核页「系统核对」的当前结论（#216）：律师改字段后防抖重算（逻辑见 lib/live-validations.ts），
// 律师再改时取消上一次（未发出的不发、已发出的中止并丢弃响应）。没有修改时不调接口，显示分析时的结论。
// 重新推出的字段（#422）随结论一起给出，由审核页换进字段表与材料面板。
// 重算结果由流程状态持有（useComplaintFlow）：切换页面、进预览页时审核页会卸载，回来后先显示上一次的，再照常重算（#541）。
import { useEffect } from 'react';
import { recheckValidations } from '@/lib/api';
import {
  liveValidationsView,
  nextOutcome,
  scheduleRecheck,
  type LiveValidations,
  type RecheckOutcome,
  type UpdateOutcome,
} from '@/lib/live-validations';
import type { CaseState } from '@/lib/types';

export function useLiveValidations(
  caseState: CaseState,
  edits: Record<string, string>,
  outcome: RecheckOutcome | null,
  /** 引用要稳定：它变了会取消正在进行的重算、重新开始 */
  updateOutcome: UpdateOutcome,
): LiveValidations {
  const { extracted_fields: original, validations: base, run_id: runId } = caseState;

  // 返回的取消函数在律师再改字段（edits 换了）或离开审核页时执行
  useEffect(
    () =>
      scheduleRecheck({
        original,
        edits,
        recheck: (validatedJson, originals, signal) =>
          recheckValidations(validatedJson, originals, runId, signal),
        onDone: (fresh) => updateOutcome((prev) => nextOutcome(prev, base, fresh)),
        onFail: () => updateOutcome((prev) => nextOutcome(prev, base, null)),
      }),
    [original, base, runId, edits, updateOutcome],
  );

  return liveValidationsView(base, edits, outcome);
}
