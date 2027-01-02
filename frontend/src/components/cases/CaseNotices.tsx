// 案件顶部的提醒：修改没存上、已到期、最后一天、补充材料或改选本案合同没有分析成功、生成后又改过或又重新分析过
import { useEffect, useState } from 'react';
import type { SaveState } from '@/lib/auto-save';
import { purgeInfo } from '@/lib/case-list';
import { supplementFailedText } from '@/lib/supplement';
import type { CaseState } from '@/lib/types';
import { Notice } from '@/components/layout/Notice';

interface CaseNoticesProps {
  caseState: CaseState;
  save: SaveState | null;
  /** 在哪一步：预览页没有「补充材料」「改选」按钮 */
  step: 'review' | 'preview';
}

const MINUTE_MS = 60_000;

/** 每分钟更新一次的当前时间：页面一直开着，进入最后一天时也会出现提醒 */
function useNow(): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), MINUTE_MS);
    return () => clearInterval(timer);
  }, []);
  return now;
}

export function CaseNotices({ caseState, save, step }: CaseNoticesProps) {
  const purge = purgeInfo(caseState.expires_at, useNow());
  const expired = save?.phase === 'expired' || purge.expired;
  const generatedVersion = caseState.generated_version;
  const changedSinceGenerated =
    generatedVersion !== null &&
    save !== null &&
    (save.version > generatedVersion || save.phase === 'saving' || save.phase === 'retrying');

  return (
    <div className="flex flex-col gap-3 empty:hidden">
      {expired && (
        <Notice tone="error">
          这个案件已到期清除，之后的修改没有保存，也不能再生成起诉状。如仍需要，请重新上传材料。
        </Notice>
      )}
      {!expired && save?.phase === 'retrying' && (
        <Notice tone="error">有修改没存上，系统正在自动重试。存上之前请不要关闭这个页面。</Notice>
      )}
      {!expired && purge.lastDay && (
        <Notice tone="error">这个案件{purge.text}，请在此之前导出起诉状。</Notice>
      )}
      {!expired && changedSinceGenerated && (
        <Notice>已生成起诉状，之后又改过。请重新生成，以免用到旧的内容。</Notice>
      )}
      {!expired && caseState.supplement_failed && (
        <Notice>
          {supplementFailedText(caseState.supplement_failure, step, caseState.failed_contract_choice)}
        </Notice>
      )}
      {!expired && caseState.generated_before_supplement && (
        <Notice>起诉状是重新分析之前生成的。请核对后重新生成，以免用到旧的内容。</Notice>
      )}
    </div>
  );
}
