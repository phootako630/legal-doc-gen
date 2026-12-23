// 登录状态：启动时向后端查询是否已登录；任一接口报「需要登录」时切回登录页。
// 启动时查不到（后端正在重启等）先自动重试，仍不行停在「连不上服务器」：不知道是谁登录就不进系统，
// 否则认不出本标签页记着的案件是谁的，新做的案件也没有归属账号。
// 登录状态全浏览器共用：切回本标签页时核对当前账号（#365），已换成别人就按换人处理并说明原因。
//
// 后端未开启登录（本地开发）时直接进入系统，不显示登录页和账号菜单。
import { useCallback, useEffect, useRef, useState } from 'react';
import {
  fetchAuthStatus,
  login as apiLogin,
  logout as apiLogout,
  type AuthStatus,
} from '@/lib/auth-api';
import { accountChange, switchedNotice } from '@/lib/account-switch';
import { nextCaseOwner } from '@/lib/case-session';
import { commitDraft } from '@/lib/draft';
import { ACCOUNT_CHANGED_EVENT, LOGIN_REQUIRED_EVENT, setPageAccount } from '@/lib/page-account';
import { AUTH_STATUS_RETRY_DELAYS, withRetries } from '@/lib/retry';

/** offline：启动时重试后仍查不到登录状态；查到之后不会再回到 loading / offline */
export type AuthPhase = 'loading' | 'offline' | 'login' | 'ready';

export interface AuthState {
  phase: AuthPhase;
  /** 后端是否开启了登录；false 时不显示账号菜单 */
  authEnabled: boolean;
  username: string | null;
  /** 页面上的案件归谁：最近一次登录的内部账号名，过期、退出后仍保留；没登录过、未开启登录为 null */
  caseOwner: string | null;
  /** 界面上显示的名字：真实姓名，没补姓名的老账号是原账号名 */
  displayName: string | null;
  /** 是否显示管理员入口；真正的权限由后端逐个接口校验 */
  isAdmin: boolean;
  /** 登录页顶部的提示（如「登录已过期」） */
  notice: string | null;
  /** 在别的标签页换人登录后，工作台顶部的说明；律师可关掉 */
  switched: string | null;
  dismissSwitched: () => void;
  /** 「连不上服务器」时点重试：重新查询登录状态 */
  reconnect: () => void;
  login: (username: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
  /** 用后端刚返回的登录状态进入系统（邀请 / 重设链接设好密码后） */
  enter: (status: AuthStatus) => void;
  /** 重新查询自己的姓名和角色（管理员改了自己的资料或角色之后） */
  refresh: () => Promise<void>;
}

const SIGNED_OUT: AuthStatus = {
  auth_enabled: true,
  username: null,
  display_name: null,
  role: null,
};

export function useAuth(): AuthState {
  const [phase, setPhase] = useState<AuthPhase>('loading');
  const [startup, setStartup] = useState(0); // 第几次启动查询：点重试加一
  const [status, setStatus] = useState<AuthStatus>({ ...SIGNED_OUT, auth_enabled: false });
  const [caseOwner, setCaseOwner] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [switched, setSwitched] = useState<string | null>(null);
  // 登录状态每变一次加一：核对请求返回时已经变过，说明结果是旧的，丢弃
  const changes = useRef(0);

  // 后端返回登录状态的地方（启动查询、登录 / 开通、刷新资料）都走这里，不漏掉换人
  const accept = useCallback((s: AuthStatus) => {
    changes.current += 1;
    setPageAccount(s.username);
    setStatus(s);
    setCaseOwner((prev) => nextCaseOwner(prev, s.username));
    setPhase(s.auth_enabled && !s.username ? 'login' : 'ready');
  }, []);

  useEffect(() => {
    const ctrl = new AbortController();
    withRetries(fetchAuthStatus, AUTH_STATUS_RETRY_DELAYS, ctrl.signal)
      .then((s) => {
        if (!ctrl.signal.aborted) accept(s);
      })
      .catch(() => {
        if (!ctrl.signal.aborted) setPhase('offline');
      });
    return () => ctrl.abort();
  }, [accept, startup]);

  const reconnect = useCallback(() => {
    setPhase('loading');
    setStartup((n) => n + 1);
  }, []);

  const signOut = useCallback(
    (reason: string | null) => {
      commitDraft(); // 换成登录页后输入框就没了；收下的留在页面上，本人重新登录后接着存，换人则一起清空
      accept(SIGNED_OUT);
      setNotice(reason);
    },
    [accept],
  );
  useEffect(() => {
    const onRequired = () => signOut('登录已过期，请重新登录');
    window.addEventListener(LOGIN_REQUIRED_EVENT, onRequired);
    return () => window.removeEventListener(LOGIN_REQUIRED_EVENT, onRequired);
  }, [signOut]);

  // 切回本标签页、或后端说浏览器已换账号时核对。查不到（断网）就当没变
  const watching = status.auth_enabled && (phase === 'ready' || phase === 'login');
  useEffect(() => {
    if (!watching) return;
    let checking = false;
    const check = async () => {
      if (checking || document.visibilityState === 'hidden') return;
      checking = true;
      const before = changes.current;
      const current = await fetchAuthStatus().catch(() => null);
      checking = false;
      if (!current || before !== changes.current) return;
      const change = accountChange(caseOwner, status, current);
      if (change === 'none') return;
      if (change === 'signed_out') return signOut('登录已退出或过期，请重新登录');
      accept(current);
      setNotice(null);
      if (change === 'switched') setSwitched(switchedNotice(current.display_name));
    };
    const onCheck = () => void check();
    window.addEventListener('focus', onCheck);
    window.addEventListener(ACCOUNT_CHANGED_EVENT, onCheck);
    document.addEventListener('visibilitychange', onCheck);
    return () => {
      window.removeEventListener('focus', onCheck);
      window.removeEventListener(ACCOUNT_CHANGED_EVENT, onCheck);
      document.removeEventListener('visibilitychange', onCheck);
    };
  }, [watching, caseOwner, status, accept, signOut]);

  const enter = useCallback(
    (s: AuthStatus) => {
      accept(s);
      setNotice(null);
      setSwitched(null);
    },
    [accept],
  );

  const login = useCallback(
    async (name: string, password: string) => enter(await apiLogin(name, password)),
    [enter],
  );

  const refresh = useCallback(async () => accept(await fetchAuthStatus()), [accept]);

  const logout = useCallback(async () => {
    await apiLogout();
    signOut(null);
  }, [signOut]);
  const dismissSwitched = useCallback(() => setSwitched(null), []);

  return {
    phase,
    authEnabled: status.auth_enabled,
    username: status.username,
    caseOwner,
    displayName: status.display_name,
    isAdmin: status.role === 'admin',
    notice,
    switched,
    dismissSwitched,
    reconnect,
    login,
    logout,
    enter,
    refresh,
  };
}
