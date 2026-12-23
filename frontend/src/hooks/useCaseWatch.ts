// 「我的案件」列表与分析结束的提醒，各页共用一份；规则在 lib/case-watch.ts
import { useEffect, useState } from 'react';
import { fetchCaseProgress, fetchCases } from '@/lib/api';
import { createCaseWatch, EMPTY_WATCH, type CaseWatch, type CaseWatchState } from '@/lib/case-watch';

export type CaseWatching = CaseWatchState &
  Pick<CaseWatch, 'reload' | 'track' | 'recheck' | 'show' | 'dismiss'>;

/** signedIn 变为 false 时（退出、登录过期）提醒与案件名称立即清掉；换人时整个工作台重新挂载，不会带过去 */
export function useCaseWatch(signedIn: boolean): CaseWatching {
  const [state, setState] = useState(EMPTY_WATCH);
  const [watch] = useState(() =>
    createCaseWatch({ fetchCases, fetchProgress: fetchCaseProgress, onChange: setState }),
  );
  useEffect(() => {
    if (!signedIn) return;
    watch.start();
    return watch.stop;
  }, [watch, signedIn]);
  const { reload, track, recheck, show, dismiss } = watch;
  return { ...state, reload, track, recheck, show, dismiss };
}
