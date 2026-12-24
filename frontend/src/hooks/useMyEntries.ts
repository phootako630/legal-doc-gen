// 分给本人的起诉要求，「我的案件」页、上传页提醒与左侧导航的件数共用一份。登录后、changed 变化时（切换页面、
// 案件走到下一步、分析结束）、回到本标签页时各读一次：管理员随时可能分来新的。读不到不影响上传和审核
import { useCallback, useEffect, useRef, useState } from 'react';
import type { MyEntries } from '@/lib/my-entries';
import { fetchMyEntries } from '@/lib/my-entries-api';
import { messageOf } from '@/lib/request';

export interface MyEntriesState {
  /** 还没取到过为 null；之后没取到时留着上一次的 */
  data: MyEntries | null;
  /** 最近一次没取到的原因 */
  error: string | null;
  reload: () => Promise<void>;
}

const NOTHING = { data: null, error: null };

/** signedIn 变为 false 时（退出、登录过期）立即清掉；换人时整个工作台重新挂载，不会带过去 */
export function useMyEntries(signedIn: boolean, changed: string): MyEntriesState {
  const [state, setState] = useState<Pick<MyEntriesState, 'data' | 'error'>>(NOTHING);
  // 先后发出的请求不一定按顺序返回，退出后才返回的也不要：只用最后一次的结果
  const latest = useRef(0);
  // 退出后不再发请求，否则后端要求登录，登录页会误报「登录已过期」。用 ref 不直接看 signedIn：
  // 退出前发出的登记表请求晚到时，调用的是当时的回调，那里的 signedIn 还是 true
  const active = useRef(false);
  const reload = useCallback(async () => {
    if (!active.current) return;
    const seq = ++latest.current;
    try {
      const data = await fetchMyEntries();
      if (seq === latest.current) setState({ data, error: null });
    } catch (err) {
      if (seq === latest.current) setState((s) => ({ ...s, error: messageOf(err) }));
    }
  }, []);

  useEffect(() => {
    active.current = signedIn; // 要在 reload 之前写
    if (signedIn) void reload();
  }, [signedIn, changed, reload]);
  useEffect(() => {
    if (!signedIn) return;
    const onVisible = () => {
      if (document.visibilityState === 'visible') void reload();
    };
    document.addEventListener('visibilitychange', onVisible);
    return () => {
      document.removeEventListener('visibilitychange', onVisible);
      latest.current += 1;
      setState(NOTHING);
    };
  }, [signedIn, reload]);

  return { ...state, reload };
}
