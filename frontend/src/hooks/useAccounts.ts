// 「账号管理」页的数据与操作：读账号和邀请列表；每次操作成功后重新读取，失败时给出中文原因
import { useCallback, useEffect, useState } from 'react';
import { fetchAccounts, type AccountList } from '@/lib/accounts-api';

const messageOf = (err: unknown) => (err instanceof Error ? err.message : '操作失败，请重试');

export function useAccounts() {
  const [data, setData] = useState<AccountList | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const reload = useCallback(async () => {
    try {
      setData(await fetchAccounts());
    } catch (err) {
      setError(messageOf(err));
    }
  }, []);
  useEffect(() => {
    void reload();
  }, [reload]);

  /** 执行一项操作并刷新列表；返回是否成功 */
  const run = useCallback(
    async (action: () => Promise<void>): Promise<boolean> => {
      setBusy(true);
      setError(null);
      try {
        await action();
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

  return { data, error, busy, run, reload };
}
