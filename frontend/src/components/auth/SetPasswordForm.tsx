// 开通账号 / 重设密码的表单：显示姓名和登录名（不可改），设两遍密码；开通时还要看完数据存放说明并勾选「已知晓」
import { useEffect, useState } from 'react';
import { TriangleAlert } from 'lucide-react';
import { PASSWORD_MIN_LENGTH, newPasswordProblem } from '@/lib/account-links';
import {
  LinkUnusableError,
  redeemAccountLink,
  type AccountLinkInfo,
  type AuthStatus,
} from '@/lib/auth-api';
import { DATA_NOTICE } from '@/lib/data-notice';
import { countFilled, type FormProgress } from '@/lib/shaft-motion';
import { AuthButton } from './AuthButton';
import { AuthField } from './AuthField';

interface SetPasswordFormProps {
  token: string;
  info: AccountLinkInfo;
  onDone: (status: AuthStatus) => void;
  /** 填写期间链接被用掉、作废或过期 */
  onUnusable: (message: string) => void;
  /** 填写进度变化时报给页面，驱动井道画面 */
  onProgress: (progress: FormProgress) => void;
}

export function SetPasswordForm(props: SetPasswordFormProps) {
  const { token, info, onDone, onUnusable, onProgress } = props;
  const [password, setPassword] = useState('');
  const [confirm, setConfirm] = useState('');
  const [accepted, setAccepted] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const isInvite = info.kind === 'invite';

  const filled = countFilled(password, confirm);
  useEffect(() => onProgress({ filled, submitting: saving }), [onProgress, filled, saving]);

  // 按钮一直可点，缺什么点了就说：置灰的按钮看不出哪里没填好
  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    const problem =
      newPasswordProblem(password, confirm) ??
      (isInvite && !accepted ? '请看完数据存放说明，勾选「已知晓」' : null);
    setError(problem);
    if (problem) return;
    setSaving(true);
    try {
      onDone(await redeemAccountLink(token, password, accepted));
    } catch (err) {
      if (err instanceof LinkUnusableError) onUnusable(err.message);
      else setError(err instanceof Error ? err.message : '设置密码失败，请重试');
      setSaving(false);
    }
  };

  return (
    <form onSubmit={submit} className="space-y-5">
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5 bg-muted/60 px-3 py-2.5 text-sm">
        <dt className="text-muted-foreground">姓名</dt>
        <dd className="font-medium break-all">{info.display_name}</dd>
        <dt className="text-muted-foreground">{isInvite ? '手机号' : '登录账号'}</dt>
        <dd className="font-medium break-all">{info.login_name}</dd>
      </dl>
      {isInvite && (
        <p className="text-xs leading-relaxed text-muted-foreground">
          以后用这个手机号和下面设的密码登录。姓名或手机号不对，请联系管理员重新发送。
        </p>
      )}
      {/* 给浏览器的密码保存功能用：把密码存到这个登录名下 */}
      <input
        type="text"
        autoComplete="username"
        value={info.login_name}
        readOnly
        tabIndex={-1}
        aria-hidden
        className="sr-only"
      />
      <AuthField
        type="password"
        label={`设置密码（至少 ${PASSWORD_MIN_LENGTH} 位）`}
        value={password}
        onChange={setPassword}
        autoComplete="new-password"
      />
      <AuthField
        type="password"
        label="再输入一次密码"
        value={confirm}
        onChange={setConfirm}
        autoComplete="new-password"
      />

      {isInvite && (
        <div className="space-y-2.5 border border-border px-3 py-2.5">
          <p className="text-sm font-medium">数据存放说明</p>
          <ul className="list-disc space-y-1 pl-4 text-xs leading-relaxed text-muted-foreground">
            {DATA_NOTICE.map((item) => (
              <li key={item}>{item}</li>
            ))}
          </ul>
          <label className="flex cursor-pointer items-center gap-2 py-1 text-sm">
            <input
              type="checkbox"
              checked={accepted}
              onChange={(e) => setAccepted(e.target.checked)}
              className="h-4 w-4 accent-primary"
            />
            已知晓
          </label>
        </div>
      )}

      {error && (
        <p role="alert" className="flex items-start gap-1.5 text-sm text-destructive">
          <TriangleAlert className="mt-0.5 h-4 w-4 shrink-0" />
          {error}
        </p>
      )}
      <AuthButton type="submit" loading={saving}>
        {isInvite ? '开通并进入系统' : '重设密码并登录'}
      </AuthButton>
    </form>
  );
}
