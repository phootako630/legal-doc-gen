// 登录页：手机号（或老账号的原账号名）+ 密码；账号凭管理员的邀请链接开通，没有注册入口
import { useState } from 'react';
import { Loader2, TriangleAlert } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { AuthCard } from './AuthCard';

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
    <AuthCard>
      <form onSubmit={submit} className="space-y-4">
        <label className="block space-y-1.5">
          <span className="text-sm font-medium text-foreground">手机号或账号</span>
          <Input
            value={username}
            onChange={(e) => setUsername(e.target.value)}
            autoComplete="username"
            autoFocus
            className="h-10"
          />
        </label>
        <label className="block space-y-1.5">
          <span className="text-sm font-medium text-foreground">密码</span>
          <Input
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            autoComplete="current-password"
            className="h-10"
          />
        </label>

        {message && (
          <p
            role="alert"
            className={`flex items-center gap-1.5 text-sm ${
              error ? 'text-destructive' : 'text-amber-700'
            }`}
          >
            <TriangleAlert className="h-4 w-4 shrink-0" />
            {message}
          </p>
        )}

        <Button
          type="submit"
          disabled={loading || !username.trim() || !password}
          className="h-10 w-full gap-2"
        >
          {loading && <Loader2 className="h-4 w-4 animate-spin" />}
          登录
        </Button>
      </form>

      <p className="mt-6 text-center text-xs text-muted-foreground">
        没有账号或忘记密码，请联系管理员发送链接
      </p>
    </AuthCard>
  );
}
