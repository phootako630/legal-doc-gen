// 登录页：手机号（或老账号的原账号名）+ 密码；账号凭管理员的邀请链接开通，没有注册入口。
// 电脑上左表单右井道画面，手机上画面收成顶部横幅
import { useState } from 'react';
import { Loader2, TriangleAlert } from 'lucide-react';
import { AppLogo } from '@/components/layout/AppLogo';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { PRODUCT_NAME_LINES, PRODUCT_SUBTITLE } from '@/lib/product';
import { ShaftScene } from './ShaftScene';

interface LoginPageProps {
  notice: string | null;
  onLogin: (username: string, password: string) => Promise<void>;
}

/** 下划线式输入框；聚焦时下划线换成轿厢的橙色，去掉 shadcn 默认的外圈 */
const FIELD_CLASS =
  'h-12 rounded-none border-0 border-b-2 border-primary px-0.5 text-base md:text-base ' +
  'focus-visible:border-login-accent focus-visible:ring-0 focus-visible:shadow-[0_2px_0_var(--login-accent)]';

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
    <div className="relative min-h-screen bg-white lg:flex">
      <main className="flex flex-col gap-6 px-5 pt-[calc(28vh+1.5rem)] pb-8 lg:min-h-screen lg:w-[42%] lg:justify-between lg:gap-8 lg:py-10 lg:pr-12 lg:pl-[7vw]">
        <div className="absolute top-4 left-4 z-10 flex items-center gap-3 rounded-lg bg-white py-1.5 pr-3 pl-1.5 font-semibold text-primary lg:static lg:p-0">
          <AppLogo className="h-10 w-10" />
          {PRODUCT_SUBTITLE}
        </div>

        <div className="w-full space-y-6 lg:max-w-96 lg:space-y-8">
          <h1 className="text-3xl leading-tight font-extrabold text-primary lg:text-[3.25rem]">
            {PRODUCT_NAME_LINES.map((line) => (
              <span key={line} className="lg:block">
                {line}
              </span>
            ))}
          </h1>
          <form onSubmit={submit} className="space-y-5">
            <label className="block">
              <span className="text-sm font-medium text-foreground">手机号或账号</span>
              <Input
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                autoComplete="username"
                autoFocus
                className={FIELD_CLASS}
              />
            </label>
            <label className="block">
              <span className="text-sm font-medium text-foreground">密码</span>
              <Input
                type="password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                autoComplete="current-password"
                className={FIELD_CLASS}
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
              className="mt-2 h-13 w-full gap-2 rounded-none text-base"
            >
              {loading && <Loader2 className="h-4 w-4 animate-spin" />}
              登录
            </Button>
          </form>
        </div>

        <p className="text-xs text-muted-foreground">没有账号或忘记密码，请联系管理员发送链接</p>
      </main>

      <ShaftScene
        hasUsername={username.trim() !== ''}
        hasPassword={password !== ''}
        submitting={loading}
        className="absolute inset-x-0 top-0 h-[28vh] lg:inset-y-0 lg:left-[42%] lg:h-auto"
      />
    </div>
  );
}
