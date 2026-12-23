// 邀请 / 重设链接打开的页面：核对姓名和登录名 → 设密码 → 直接进入系统。
// 链接不能用时显示原因；浏览器里已登录着某个账号时，先问是否退出再继续。主要在手机微信里打开
import { useCallback, useEffect, useState } from 'react';
import { Loader2, TriangleAlert } from 'lucide-react';
import { Button } from '@/components/ui/button';
import {
  LinkUnusableError,
  openAccountLink,
  type AccountLinkInfo,
  type AuthStatus,
} from '@/lib/auth-api';
import { AuthCard } from './AuthCard';
import { SetPasswordForm } from './SetPasswordForm';

interface AccountLinkPageProps {
  token: string;
  /** 浏览器里已登录账号显示的名字；未登录为 null */
  signedInAs: string | null;
  /** 页面上开着案件：退出前说明它会关闭，之后到哪里找 */
  hasOpenCase: boolean;
  onSignOut: () => Promise<void>;
  onDone: (status: AuthStatus) => void;
  /** 不用这个链接，去登录页（已登录则回系统） */
  onLeave: () => void;
}

type Failure = { message: string; unusable: boolean };

const toFailure = (err: unknown): Failure => ({
  message: err instanceof Error ? err.message : '打开链接失败，请重试',
  unusable: err instanceof LinkUnusableError,
});

export function AccountLinkPage(props: AccountLinkPageProps) {
  const { token, signedInAs, hasOpenCase, onSignOut, onDone, onLeave } = props;
  const [info, setInfo] = useState<AccountLinkInfo | null>(null);
  const [failure, setFailure] = useState<Failure | null>(null);

  const open = useCallback(() => {
    setFailure(null);
    openAccountLink(token)
      .then(setInfo)
      .catch((err: unknown) => setFailure(toFailure(err)));
  }, [token]);
  useEffect(open, [open]);

  if (failure) {
    return (
      <AuthCard>
        <div className="space-y-5 text-center">
          <TriangleAlert className="mx-auto h-8 w-8 text-amber-600" />
          <h2 className="text-base font-semibold">
            {failure.unusable ? '这个链接不能使用' : '暂时打不开这个链接'}
          </h2>
          <p role="alert" className="text-sm leading-relaxed text-muted-foreground">
            {failure.message}
          </p>
          <div className="space-y-2">
            {!failure.unusable && (
              <Button onClick={open} className="h-10 w-full">
                重试
              </Button>
            )}
            <Button variant="outline" onClick={onLeave} className="h-10 w-full">
              {signedInAs ? '返回系统' : '去登录'}
            </Button>
          </div>
        </div>
      </AuthCard>
    );
  }

  if (!info) {
    return (
      <AuthCard>
        <p className="flex items-center justify-center gap-2 text-sm text-muted-foreground">
          <Loader2 className="h-4 w-4 animate-spin" />
          正在打开链接…
        </p>
      </AuthCard>
    );
  }

  if (signedInAs) {
    return (
      <AuthCard>
        <SwitchAccount
          signedInAs={signedInAs}
          info={info}
          hasOpenCase={hasOpenCase}
          onSignOut={onSignOut}
          onLeave={onLeave}
        />
      </AuthCard>
    );
  }

  return (
    <AuthCard>
      <SetPasswordForm
        token={token}
        info={info}
        onDone={onDone}
        onUnusable={(message) => setFailure({ message, unusable: true })}
      />
    </AuthCard>
  );
}

/** 已登录着账号时点开链接（管理员自己试点、同一台电脑换人）：不悄悄换掉当前登录 */
function SwitchAccount({
  signedInAs,
  info,
  hasOpenCase,
  onSignOut,
  onLeave,
}: Pick<AccountLinkPageProps, 'hasOpenCase' | 'onSignOut' | 'onLeave'> & {
  signedInAs: string;
  info: AccountLinkInfo;
}) {
  const [leaving, setLeaving] = useState(false);
  const purpose = info.kind === 'invite' ? '开通账号' : '重设密码';
  return (
    <div className="space-y-5 text-center">
      <h2 className="text-base font-semibold">当前已登录「{signedInAs}」</h2>
      <p className="text-sm leading-relaxed text-muted-foreground">
        这个链接是给「{info.display_name}」{purpose}用的。继续的话会先退出当前账号
        {hasOpenCase ? '，页面上打开的案件会关闭，之后可在「我的案件」里接着做' : ''}。
      </p>
      <div className="space-y-2">
        <Button onClick={onLeave} className="h-10 w-full">
          返回系统，不使用链接
        </Button>
        <Button
          variant="outline"
          disabled={leaving}
          className="h-10 w-full gap-2"
          onClick={() => {
            setLeaving(true);
            void onSignOut().finally(() => setLeaving(false));
          }}
        >
          {leaving && <Loader2 className="h-4 w-4 animate-spin" />}
          退出当前账号并继续
        </Button>
      </div>
    </div>
  );
}
