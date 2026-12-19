// 系统标志（法律天平图标）：页头与登录页共用
import { cn } from '@/lib/utils';

export function AppLogo({ className }: { className?: string }) {
  return (
    <div
      className={cn(
        'flex h-8 w-8 items-center justify-center rounded-md bg-primary text-primary-foreground',
        className,
      )}
    >
      {/* 天平图形与 public/favicon.svg 相同，改一处须同步另一处 */}
      <svg viewBox="0 0 24 24" className="h-[62%] w-[62%] fill-current" aria-hidden>
        <circle cx="12" cy="3.6" r="1.6" />
        <path d="M11.1 5h1.8v13.2h-1.8z" />
        <path d="M3.2 6.6h17.6v1.8H3.2z" />
        <path d="M7 19.2c0-.66.54-1.2 1.2-1.2h7.6c.66 0 1.2.54 1.2 1.2V21H7z" />
        <path d="M4.1 7.3 1.3 13.6h1.5L4.1 10.6l1.3 3h1.5L4.1 7.3Zm15.8 0-2.8 6.3h1.5l1.3-3 1.3 3h1.5l-2.8-6.3Z" />
        <path d="M.8 14h6.6a3.3 3.3 0 0 1-6.6 0Zm15.8 0h6.6a3.3 3.3 0 0 1-6.6 0Z" />
      </svg>
    </div>
  );
}
