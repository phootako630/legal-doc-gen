// 邀请 / 重设链接打开的页面：核对姓名和登录名 → 设密码 → 直接进入系统。
// 链接不能用时显示原因；浏览器里已登录着某个账号时，先问是否退出再继续。主要在手机微信里打开
import { useCallback, useEffect, useState } from 'react';
import { Loader2, TriangleAlert } from 'lucide-react';
import {
  LinkUnusableError,
  openAccountLink,
  type AccountLinkInfo,
  type AuthStatus,
} from '@/lib/auth-api';
import { EMPTY_FORM, type FormProgress } from '@/lib/shaft-motion';
import { AuthButton } from './AuthButton';
import { AuthLayout } from './AuthLayout';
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
  const [progress, setProgress] = useState<FormProgress>(EMPTY_FORM);

  const open = useCallback(() => {
    setFailure(null);
    openAccountLink(token)
      .then(setInfo)
      .catch((err: unknown) => setFailure(toFailure(err)));
  }, [token]);
  useEffect(open, [open]);

  if (failure) {
    return (
      <AuthLayout title={failure.unusable ? '这个链接不能使用' : '暂时打不开这个链接'}>
        <p role="alert" className="flex items-start gap-1.5 text-sm leading-relaxed">
          <TriangleAlert className="mt-1 h-4 w-4 shrink-0 text-status-review" />
          {failure.message}
        </p>
        <div className="space-y-2">
          {!failure.unusable && <AuthButton onClick={open}>重试</AuthButton>}
          <AuthButton variant="outline" onClick={onLeave}>
            {signedInAs ? '返回系统' : '去登录'}
          </AuthButton>
        </div>
      </AuthLayout>
    );
  }

  if (!info) {
    const opening = (
      <span className="flex items-center gap-3">
        <Loader2 className="h-6 w-6 shrink-0 animate-spin" />
        正在打开链接…
      </span>
    );
    return <AuthLayout title={opening} />;
  }

  if (signedInAs) {
    return (
      <AuthLayout title={`当前已登录「${signedInAs}」`}>
        <SwitchAccount
          info={info}
          hasOpenCase={hasOpenCase}
          onSignOut={onSignOut}
          onLeave={onLeave}
        />
      </AuthLayout>
    );
  }

  return (
    <AuthLayout title={info.kind === 'invite' ? '开通账号' : '重设密码'} progress={progress}>
      <SetPasswordForm
        token={token}
        info={info}
        onDone={onDone}
        onUnusable={(message) => setFailure({ message, unusable: true })}
        onProgress={setProgress}
      />
    </AuthLayout>
  );
}

/** 已登录着账号时点开链接（管理员自己试点、同一台电脑换人）：不悄悄换掉当前登录 */
function SwitchAccount({
  info,
  hasOpenCase,
  onSignOut,
  onLeave,
}: Pick<AccountLinkPageProps, 'hasOpenCase' | 'onSignOut' | 'onLeave'> & {
  info: AccountLinkInfo;
}) {
  const [leaving, setLeaving] = useState(false);
  const purpose = info.kind === 'invite' ? '开通账号' : '重设密码';
  return (
    <>
      <p className="text-sm leading-relaxed text-muted-foreground">
        这个链接是给「{info.display_name}」{purpose}用的。继续的话会先退出当前账号
        {hasOpenCase ? '，页面上打开的案件会关闭，之后可在「我的案件」里接着做' : ''}。
      </p>
      <div className="space-y-2">
        <AuthButton onClick={onLeave}>返回系统，不使用链接</AuthButton>
        <AuthButton
          variant="outline"
          loading={leaving}
          onClick={() => {
            setLeaving(true);
            void onSignOut().finally(() => setLeaving(false));
          }}
        >
          退出当前账号并继续
        </AuthButton>
      </div>
    </>
  );
}
