// 审核页「系统核对」的当前结论（#216）：律师改字段后防抖重算（逻辑见 lib/live-validations.ts），
// 律师再改时取消上一次（未发出的不发、已发出的中止并丢弃响应）。没有修改时不调接口，显示分析时的结论。
// 重新推出的字段（#422）随结论一起给出，由审核页换进字段表与材料面板。
import { useEffect, useState } from 'react';
import { recheckValidations } from '@/lib/api';
import {
  liveValidationsView,
  nextOutcome,
  scheduleRecheck,
  type LiveValidations,
  type RecheckOutcome,
} from '@/lib/live-validations';
import type { CaseState } from '@/lib/types';

export function useLiveValidations(
  caseState: CaseState,
  edits: Record<string, string>,
): LiveValidations {
  const [outcome, setOutcome] = useState<RecheckOutcome | null>(null);
  const { extracted_fields: original, validations: base, run_id: runId } = caseState;

  // 返回的取消函数在律师再改字段（edits 换了）或离开审核页时执行
  useEffect(
    () =>
      scheduleRecheck({
        original,
        edits,
        recheck: (validatedJson, signal) => recheckValidations(validatedJson, runId, signal),
        onDone: (fresh) => setOutcome((prev) => nextOutcome(prev, base, fresh, edits)),
        onFail: () => setOutcome((prev) => nextOutcome(prev, base, null, edits)),
      }),
    [original, base, runId, edits],
  );

  return liveValidationsView(base, edits, outcome);
}
