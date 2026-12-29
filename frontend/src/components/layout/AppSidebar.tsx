// 工作台左侧导航：产品标识、功能入口（起诉状生成 / 我的案件 / 原告信息表，管理员另有起诉登记表、账号管理；最后是使用说明）、账号区与使用声明。
// 审核工作区在 1280–1599px 等较窄宽度下收成图标栏（#257）：只留图标，文字放到悬停提示和读屏标签里。
import { BookOpen, Building2, ClipboardList, FileText, FolderOpen, Info, Users } from 'lucide-react';
import { PRODUCT_NAME, PRODUCT_SUBTITLE } from '@/lib/product';
import { OVERDUE_DAYS } from '@/lib/register';
import { cn } from '@/lib/utils';
import { AppLogo } from './AppLogo';
import { UserMenu } from '@/components/auth/UserMenu';

export type AppView = 'flow' | 'cases' | 'branches' | 'register' | 'accounts' | 'guide';

const NAV: { key: AppView; label: string; icon: typeof FileText; adminOnly?: boolean }[] = [
  { key: 'flow', label: '起诉状生成', icon: FileText },
  { key: 'cases', label: '我的案件', icon: FolderOpen },
  { key: 'branches', label: '原告信息表', icon: Building2 },
  { key: 'register', label: '起诉登记表', icon: ClipboardList, adminOnly: true },
  { key: 'accounts', label: '账号管理', icon: Users, adminOnly: true },
  { key: 'guide', label: '使用说明', icon: BookOpen },
];

interface AppSidebarProps {
  view: AppView;
  onNavigate: (view: AppView) => void;
  isAdmin: boolean;
  /** 起诉登记表里收到超过 OVERDUE_DAYS 天仍没开始的件数 */
  overdueCount: number;
  /** 分给本人、还没开始的起诉要求件数，显示在「我的案件」旁 */
  assignedCount: number;
  /** 当前账号显示的名字；开启登录时才有账号区 */
  displayName?: string | null;
  onLogout?: () => Promise<void>;
  /** 收成图标栏（审核工作区、预览页较窄宽度下，把宽度让给正文） */
  collapsed?: boolean;
}

const DISCLAIMER =
  'v1.0 内部版 · 仅供内部律师团队使用。生成内容须经人工复核后方可使用，不构成法律意见。';

type Counts = Pick<AppSidebarProps, 'overdueCount' | 'assignedCount'>;
/** 入口旁的提醒：件数与说明；没有要提醒的为空 */
function reminderOf(key: AppView, { overdueCount, assignedCount }: Counts) {
  if (key === 'cases' && assignedCount > 0)
    return { count: assignedCount, text: `${assignedCount} 件分给您的起诉要求还没开始` };
  if (key === 'register' && overdueCount > 0)
    return { count: overdueCount, text: `${overdueCount} 件超过 ${OVERDUE_DAYS} 天没开始` };
  return null;
}
const navFor = (props: AppSidebarProps) =>
  NAV.filter((n) => props.isAdmin || !n.adminOnly).map((n) => ({
    ...n,
    reminder: reminderOf(n.key, props),
  }));
/** 键盘聚焦的外圈：深色底上用侧栏自己的颜色 */
const FOCUS = 'outline-none focus-visible:ring-3 focus-visible:ring-sidebar-ring';
const COUNT = 'rounded-full bg-destructive text-center font-medium text-white tabular-nums';

export function AppSidebar(props: AppSidebarProps) {
  if (props.collapsed) return <CollapsedSidebar {...props} />;
  const { view, onNavigate, displayName, onLogout } = props;
  return (
    <aside className="sticky top-0 flex h-screen w-sidebar shrink-0 flex-col bg-sidebar text-sidebar-foreground">
      <div className="flex h-header items-center gap-2 border-b border-sidebar-border px-4">
        <AppLogo className="bg-sidebar-primary text-sidebar-primary-foreground" />
        <div className="min-w-0">
          <p className="text-sm font-semibold leading-tight text-sidebar-accent-foreground">{PRODUCT_NAME}</p>
          <p className="truncate text-xs leading-tight text-sidebar-foreground/70">{PRODUCT_SUBTITLE}</p>
        </div>
      </div>

      <nav aria-label="功能导航" className="flex flex-col gap-0.5 p-2">
        {navFor(props).map(({ key, label, icon: Icon, reminder }) => (
          <button
            key={key}
            type="button"
            onClick={() => onNavigate(key)}
            aria-current={view === key ? 'page' : undefined}
            className={cn(
              'flex items-center gap-2 rounded-md px-2 py-2 text-sm font-medium transition-colors',
              FOCUS,
              view === key
                ? 'bg-sidebar-accent text-sidebar-accent-foreground'
                : 'hover:bg-sidebar-accent/60 hover:text-sidebar-accent-foreground',
            )}
          >
            <Icon className="h-4 w-4" />
            {label}
            {reminder && (
              <span
                role="img"
                aria-label={reminder.text}
                title={reminder.text}
                className={cn(COUNT, 'ml-auto min-w-5 px-1.5 text-xs leading-5')}
              >
                {reminder.count}
              </span>
            )}
          </button>
        ))}
      </nav>

      <div className="mt-auto flex flex-col gap-3 border-t border-sidebar-border px-2 py-4">
        {displayName && onLogout && <UserMenu displayName={displayName} onLogout={onLogout} />}
        <p className="px-2 text-xs leading-relaxed text-sidebar-foreground/60">{DISCLAIMER}</p>
      </div>
    </aside>
  );
}

/** 图标栏：功能入口只留图标；账号区收成账号图标菜单，使用声明放进提示图标 */
function CollapsedSidebar(props: AppSidebarProps) {
  const { view, onNavigate, displayName, onLogout } = props;
  return (
    <aside className="sticky top-0 flex h-screen w-14 shrink-0 flex-col items-center bg-sidebar text-sidebar-foreground">
      <div className="flex h-header w-full items-center justify-center border-b border-sidebar-border">
        <AppLogo className="bg-sidebar-primary text-sidebar-primary-foreground" />
      </div>

      <nav aria-label="功能导航" className="flex flex-col items-center gap-1 py-3">
        {navFor(props).map(({ key, label, icon: Icon, reminder }) => (
          <button
            key={key}
            type="button"
            onClick={() => onNavigate(key)}
            aria-current={view === key ? 'page' : undefined}
            aria-label={[label, reminder?.text].filter(Boolean).join('，')}
            title={[label, reminder?.text].filter(Boolean).join('，')}
            className={cn(
              'relative flex h-9 w-9 items-center justify-center rounded-md transition-colors',
              FOCUS,
              view === key
                ? 'bg-sidebar-accent text-sidebar-accent-foreground'
                : 'hover:bg-sidebar-accent/60 hover:text-sidebar-accent-foreground',
            )}
          >
            <Icon className="h-4 w-4" />
            {reminder && (
              <span className={cn(COUNT, 'absolute top-0 right-0 min-w-4 px-1 text-xs leading-4')}>
                {reminder.count}
              </span>
            )}
          </button>
        ))}
      </nav>

      <div className="mt-auto flex flex-col items-center gap-2 border-t border-sidebar-border py-3">
        {displayName && onLogout && <UserMenu displayName={displayName} onLogout={onLogout} compact />}
        <span
          role="img"
          aria-label={DISCLAIMER}
          title={DISCLAIMER}
          className="flex h-9 w-9 items-center justify-center text-sidebar-foreground/60"
        >
          <Info className="h-4 w-4" />
        </span>
      </div>
    </aside>
  );
}
