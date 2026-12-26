// 「账号管理」页的数据与操作：读账号和邀请列表；每次操作后重新读取，失败时给出中文原因（操作和读取都失败时
// 两个都给）
import { useCallback, useEffect, useState } from 'react';
import { fetchAccounts, type AccountList } from '@/lib/accounts-api';
import { joinReasons, messageOf } from '@/lib/request';

export function useAccounts() {
  const [data, setData] = useState<AccountList | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  /** actionError 是刚才那项操作失败的原因，读取也失败时一起显示 */
  const reload = useCallback(async (actionError: string | null = null) => {
    try {
      setData(await fetchAccounts());
    } catch (err) {
      setError(joinReasons(actionError, messageOf(err)));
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
      let failed: string | null = null;
      try {
        await action();
      } catch (err) {
        failed = messageOf(err);
        setError(failed);
      }
      await reload(failed);
      setBusy(false);
      return failed === null;
    },
    [reload],
  );

  /** 只重新读取：律师自己开通、登录后，管理员手动刷新才看得到；读取成功时上次的错误提示也随之消失 */
  const refresh = useCallback(() => run(async () => {}), [run]);

  const dismissError = useCallback(() => setError(null), []);

  return { data, error, busy, run, refresh, dismissError };
}
