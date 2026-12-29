// 登录页：手机号（或老账号的原账号名）+ 密码；账号凭管理员的邀请链接开通，没有注册入口
import { useState } from 'react';
import { TriangleAlert } from 'lucide-react';
import { countFilled } from '@/lib/shaft-motion';
import { AuthButton } from './AuthButton';
import { AuthField } from './AuthField';
import { AuthLayout } from './AuthLayout';

interface LoginPageProps {
  notice: string | null;
  onLogin: (username: string, password: string) => Promise<void>;
}

export function LoginPage({ notice, onLogin }: LoginPageProps) {
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!username.trim() || !password) return;
    setLoading(true);
    setError(null);
    try {
      await onLogin(username.trim(), password);
    } catch (err) {
      setError(err instanceof Error ? err.message : '登录失败，请重试');
      setPassword('');
    } finally {
      setLoading(false);
    }
  };

  const message = error ?? notice;

  return (
    <AuthLayout
      help="没有账号或忘记密码，请联系管理员发送链接"
      progress={{ filled: countFilled(username.trim(), password), submitting: loading }}
    >
      <form onSubmit={submit} className="space-y-6">
        <AuthField
          label="手机号或账号"
          value={username}
          onChange={setUsername}
          autoComplete="username"
          autoFocus
        />
        <AuthField
          label="密码"
          type="password"
          value={password}
          onChange={setPassword}
          autoComplete="current-password"
        />

        {message && (
          <p
            role="alert"
            className={`flex items-center gap-1.5 text-sm ${
              error ? 'text-destructive' : 'text-status-review'
            }`}
          >
            <TriangleAlert className="h-4 w-4 shrink-0" />
            {message}
          </p>
        )}

        <AuthButton type="submit" loading={loading} disabled={!username.trim() || !password}>
          登录
        </AuthButton>
      </form>
    </AuthLayout>
  );
}
