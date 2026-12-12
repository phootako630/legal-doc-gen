// 工作台左侧导航：产品标识、功能入口（起诉状生成 / 原告信息表）、账号区与使用声明
import { Building2, FileText } from 'lucide-react';
import { cn } from '@/lib/utils';
import { AppLogo } from './AppLogo';
import { UserMenu } from '@/components/auth/UserMenu';

export type AppView = 'flow' | 'branches';

const NAV: { key: AppView; label: string; icon: typeof FileText }[] = [
  { key: 'flow', label: '起诉状生成', icon: FileText },
  { key: 'branches', label: '原告信息表', icon: Building2 },
];

interface AppSidebarProps {
  view: AppView;
  onNavigate: (view: AppView) => void;
  /** 开启登录时才有账号区 */
  username?: string | null;
  onLogout?: () => Promise<void>;
}

export function AppSidebar({ view, onNavigate, username, onLogout }: AppSidebarProps) {
  return (
    <aside className="sticky top-0 flex h-screen w-sidebar shrink-0 flex-col bg-sidebar text-sidebar-foreground">
      <div className="flex h-header items-center gap-2.5 border-b border-sidebar-border px-4">
        <AppLogo className="bg-sidebar-primary text-sidebar-primary-foreground" />
        <div className="min-w-0">
          <p className="text-sm font-semibold leading-tight text-sidebar-accent-foreground">起诉状助手</p>
          <p className="truncate text-[11px] leading-tight text-sidebar-foreground/70">安装合同纠纷</p>
        </div>
      </div>

      <nav aria-label="功能导航" className="flex flex-col gap-0.5 p-3">
        {NAV.map(({ key, label, icon: Icon }) => (
          <button
            key={key}
            type="button"
            onClick={() => onNavigate(key)}
            aria-current={view === key ? 'page' : undefined}
            className={cn(
              'flex items-center gap-2.5 rounded-md px-3 py-2 text-sm font-medium transition-colors',
              view === key
                ? 'bg-sidebar-accent text-sidebar-accent-foreground'
                : 'hover:bg-sidebar-accent/60 hover:text-sidebar-accent-foreground',
            )}
          >
            <Icon className="h-4 w-4" />
            {label}
          </button>
        ))}
      </nav>

      <div className="mt-auto flex flex-col gap-3 border-t border-sidebar-border p-4">
        {username && onLogout && <UserMenu username={username} onLogout={onLogout} />}
        <p className="text-[11px] leading-relaxed text-sidebar-foreground/60">
          v1.0 内部版 · 仅供内部律师团队使用。生成内容须经人工复核后方可使用，不构成法律意见。
        </p>
      </div>
    </aside>
  );
}
