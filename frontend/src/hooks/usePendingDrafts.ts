// 本人已到期、还没交定稿的案件（#453）：打开「我的案件」页时读一次，补传、去掉、点「刷新」后再读
import { useCallback, useEffect, useRef, useState } from 'react';
import { fetchPendingDrafts } from '@/lib/final-draft-api';
import { messageOf } from '@/lib/request';
import type { PendingDraftList } from '@/lib/types';

export interface PendingDraftsState {
  /** 还没取到过为 null；之后没取到时留着上一次的 */
  data: PendingDraftList | null;
  /** 最近一次没取到的原因 */
  error: string | null;
  reload: () => Promise<void>;
}

export function usePendingDrafts(): PendingDraftsState {
  const [state, setState] = useState<Omit<PendingDraftsState, 'reload'>>({ data: null, error: null });
  // 先后发出的请求不一定按顺序返回：只用最后一次的结果
  const latest = useRef(0);
  const reload = useCallback(async () => {
    const seq = ++latest.current;
    try {
      const data = await fetchPendingDrafts();
      if (seq === latest.current) setState({ data, error: null });
    } catch (err) {
      if (seq === latest.current) setState((s) => ({ ...s, error: messageOf(err) }));
    }
  }, []);
  useEffect(() => {
    void reload();
  }, [reload]);
  return { ...state, reload };
}
