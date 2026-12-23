// 左侧导航「起诉登记表」旁的件数（仅管理员）：收到超过 OVERDUE_DAYS 天仍没开始的。
// 登录后与每次切换页面时读一次；读不到就不显示，不打扰律师正在做的事
import { useEffect, useState } from 'react';
import { fetchOverdueCount } from '@/lib/register-api';

export function useOverdueCount(isAdmin: boolean, view: string) {
  const [count, setCount] = useState(0);
  useEffect(() => {
    if (!isAdmin) return;
    let stale = false;
    fetchOverdueCount()
      .then((n) => !stale && setCount(n))
      .catch(() => {});
    return () => {
      stale = true;
    };
  }, [isAdmin, view]);
  return { count: isAdmin ? count : 0, setCount };
}
