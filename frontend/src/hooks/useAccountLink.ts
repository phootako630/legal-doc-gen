// 网址里的邀请 / 重设链接：页面打开时、以及在已打开的页面里粘贴链接时读出令牌
//
// 令牌留在地址栏直到用掉或离开：律师刷新页面、从微信「在浏览器打开」时链接仍可用；设好密码后立即清掉。
import { useCallback, useEffect, useState } from 'react';
import { readAccountLinkToken } from '@/lib/account-links';

export function useAccountLink() {
  const [token, setToken] = useState(() => readAccountLinkToken(window.location.hash));

  useEffect(() => {
    // 同一标签页里只改 # 之后的部分不会重新加载页面
    const onHashChange = () => setToken(readAccountLinkToken(window.location.hash));
    window.addEventListener('hashchange', onHashChange);
    return () => window.removeEventListener('hashchange', onHashChange);
  }, []);

  const clear = useCallback(() => {
    // 替换当前历史记录：按「后退」也回不到带令牌的网址
    window.history.replaceState(null, '', window.location.pathname + window.location.search);
    setToken(null);
  }, []);

  return { token, clear };
}
