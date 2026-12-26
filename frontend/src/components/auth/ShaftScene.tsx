// 登录页的井道画面：先显示静态图，电脑上再换成会动的三维画面；手机、系统设了「减少动态效果」、
// 画不了三维或下载失败时就一直是静态图，不影响登录。
// 静态图就是三维画面在 1440×900 窗口下的截图，改了 shaft-scene.ts 的外观要重新截
import { useEffect, useRef, useState } from 'react';
import poster from '@/assets/login-shaft.webp';
import type { LoginProgress } from '@/lib/shaft-motion';
import type { ShaftScene as Scene } from '@/lib/shaft-scene';
import { cn } from '@/lib/utils';

/** 与 LoginPage 左右分栏的断点（lg）一致；手机上画面只是一条横幅，不值得多下载几百 KB */
const ANIMATE_QUERY = '(min-width: 64rem) and (prefers-reduced-motion: no-preference)';

export function ShaftScene({
  hasUsername,
  hasPassword,
  submitting,
  className,
}: LoginProgress & { className?: string }) {
  const stage = useRef<HTMLDivElement>(null);
  const [scene, setScene] = useState<Scene | null>(null);
  const [animate, setAnimate] = useState(() => window.matchMedia(ANIMATE_QUERY).matches);

  useEffect(() => {
    const query = window.matchMedia(ANIMATE_QUERY);
    const update = () => setAnimate(query.matches);
    query.addEventListener('change', update);
    return () => query.removeEventListener('change', update);
  }, []);

  useEffect(() => {
    if (!animate) return;
    let current: Scene | null = null;
    let cancelled = false;
    const stop = () => {
      cancelled = true;
      current?.dispose();
      current = null;
      setScene(null);
    };
    import('@/lib/shaft-scene')
      .then(({ createShaftScene }) => {
        if (cancelled || !stage.current) return;
        current = createShaftScene(stage.current, stop);
        setScene(current);
      })
      // 装饰画面，起不来就留着静态图，不打扰律师
      .catch(() => undefined);
    return stop;
  }, [animate]);

  useEffect(() => {
    scene?.setProgress({ hasUsername, hasPassword, submitting });
  }, [scene, hasUsername, hasPassword, submitting]);

  return (
    <div aria-hidden className={cn('overflow-hidden bg-accent', className)}>
      <img
        src={poster}
        alt=""
        className="absolute inset-0 h-full w-full object-cover object-[50%_65%]"
      />
      <div
        ref={stage}
        className={cn(
          'absolute inset-0 transition-opacity duration-500',
          scene ? 'opacity-100' : 'opacity-0',
        )}
      />
    </div>
  );
}
