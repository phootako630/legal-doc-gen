// 「起诉登记表」页的数据与操作：读整张表；每次操作后重新读取，失败时给出中文原因，成功时可以带一句说明
import { useCallback, useEffect, useRef, useState } from 'react';
import type { Register } from '@/lib/register';
import { fetchRegister } from '@/lib/register-api';
import { messageOf } from '@/lib/request';

export function useRegister(onOverdue: (count: number) => void) {
  const [data, setData] = useState<Register | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  // 先后发出的请求不一定按顺序返回：只用最后一次的结果
  const latest = useRef(0);
  const reload = useCallback(async () => {
    const seq = ++latest.current;
    try {
      const next = await fetchRegister();
      if (seq !== latest.current) return;
      setData(next);
      onOverdue(next.entries.filter((e) => e.overdue).length);
    } catch (err) {
      if (seq === latest.current) setError(messageOf(err));
    }
  }, [onOverdue]);
  useEffect(() => {
    void reload();
  }, [reload]);

  /** 执行一项操作并刷新整张表；返回是否成功。操作返回的文字显示在页面底部 */
  const run = useCallback(
    async (action: () => Promise<string | void>): Promise<boolean> => {
      setBusy(true);
      setError(null);
      setNotice(null);
      try {
        setNotice((await action()) ?? null);
        return true;
      } catch (err) {
        setError(messageOf(err));
        return false;
      } finally {
        await reload();
        setBusy(false);
      }
    },
    [reload],
  );

  /** 关掉失败原因和成功说明 */
  const dismiss = useCallback(() => {
    setError(null);
    setNotice(null);
  }, []);

  return { data, error, notice, busy, run, dismiss };
}
