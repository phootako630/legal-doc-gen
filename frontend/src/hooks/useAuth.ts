// 登录状态：启动时向后端查询是否已登录；任一接口报「需要登录」时切回登录页。
// 启动时查不到（后端正在重启等）先自动重试，仍不行停在「连不上服务器」：不知道是谁登录就不进系统，
// 否则「继续上次的案件」认不出是谁的，新做的案件也没有归属账号。
//
// 后端未开启登录（本地开发）时直接进入系统，不显示登录页和账号菜单。
import { useCallback, useEffect, useState } from 'react';
import {
  LOGIN_REQUIRED_EVENT,
  fetchAuthStatus,
  login as apiLogin,
  logout as apiLogout,
  type AuthStatus,
} from '@/lib/auth-api';
import { nextCaseOwner } from '@/lib/case-session';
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

  // 后端返回登录状态的地方（启动查询、登录 / 开通、刷新资料）都走这里，不漏掉换人
  const accept = useCallback((s: AuthStatus) => {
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

  useEffect(() => {
    const onRequired = () => {
      setStatus(SIGNED_OUT);
      setNotice('登录已过期，请重新登录');
      setPhase('login');
    };
    window.addEventListener(LOGIN_REQUIRED_EVENT, onRequired);
    return () => window.removeEventListener(LOGIN_REQUIRED_EVENT, onRequired);
  }, []);

  const enter = useCallback(
    (s: AuthStatus) => {
      accept(s);
      setNotice(null);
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
    setStatus(SIGNED_OUT);
    setNotice(null);
    setPhase('login');
  }, []);

  return {
    phase,
    authEnabled: status.auth_enabled,
    username: status.username,
    caseOwner,
    displayName: status.display_name,
    isAdmin: status.role === 'admin',
    notice,
    reconnect,
    login,
    logout,
    enter,
    refresh,
  };
}
