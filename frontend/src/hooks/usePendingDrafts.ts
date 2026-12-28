// 本人已到期、还没交定稿的案件（#453）：打开「我的案件」页时读一次，补传、去掉、点「刷新」后再读
import { useCallback, useEffect, useRef, useState } from 'react';
import { withoutCase } from '@/lib/final-draft';
import { fetchPendingDrafts } from '@/lib/final-draft-api';
import { messageOf } from '@/lib/request';
import type { PendingDraftList } from '@/lib/types';

export interface PendingDraftsState {
  /** 还没取到过为 null；之后没取到时留着上一次的 */
  data: PendingDraftList | null;
  /** 最近一次没取到的原因 */
  error: string | null;
  reload: () => Promise<void>;
  /** 刚交上、去掉的：先从列表里移除，再重新读取 */
  remove: (runId: string) => void;
}

export function usePendingDrafts(): PendingDraftsState {
  const [state, setState] = useState<Pick<PendingDraftsState, 'data' | 'error'>>({
    data: null,
    error: null,
  });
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
  const remove = useCallback(
    (runId: string) => {
      setState((s) => ({ ...s, data: withoutCase(s.data, runId) }));
      void reload(); // 同时让更早发出、还没返回的读取作废，它带回来的是移除之前的列表
    },
    [reload],
  );
  useEffect(() => {
    void reload();
  }, [reload]);
  return { ...state, reload, remove };
}
