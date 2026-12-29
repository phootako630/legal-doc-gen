// 左侧导航底部的账号区：显示当前登录账号，提供「修改密码」与「退出登录」；
// 导航收成图标栏时（compact，#257）只显示图标，文字放到悬停提示和读屏标签里
import { useState } from 'react';
import { KeyRound, LogOut, UserRound } from 'lucide-react';
import { ChangePasswordDialog } from './ChangePasswordDialog';

interface UserMenuProps {
  /** 显示的名字：真实姓名，没补姓名的老账号是原账号名 */
  displayName: string;
  onLogout: () => Promise<void>;
  compact?: boolean;
}

export function UserMenu({ displayName, onLogout, compact }: UserMenuProps) {
  const [pwOpen, setPwOpen] = useState(false);
  const [leaving, setLeaving] = useState(false);

  const logout = async () => {
    setLeaving(true);
    try {
      await onLogout();
    } finally {
      setLeaving(false);
    }
  };

  const itemClass =
    'flex items-center gap-2 rounded-md px-2 py-1.5 text-sm transition-colors outline-none hover:bg-sidebar-accent hover:text-sidebar-accent-foreground focus-visible:ring-3 focus-visible:ring-sidebar-ring disabled:opacity-50';

  if (compact) {
    const iconClass =
      'flex h-9 w-9 items-center justify-center rounded-md transition-colors outline-none hover:bg-sidebar-accent hover:text-sidebar-accent-foreground focus-visible:ring-3 focus-visible:ring-sidebar-ring disabled:opacity-50';
    return (
      <div className="flex flex-col items-center gap-1">
        <span
          role="img"
          aria-label={`当前账号：${displayName}`}
          title={`当前账号：${displayName}`}
          className="flex h-9 w-9 items-center justify-center text-sidebar-accent-foreground"
        >
          <UserRound className="h-4 w-4" />
        </span>
        <button
          type="button"
          onClick={() => setPwOpen(true)}
          aria-label="修改密码"
          title="修改密码"
          className={iconClass}
        >
          <KeyRound className="h-4 w-4" />
        </button>
        <button
          type="button"
          onClick={logout}
          disabled={leaving}
          aria-label="退出登录"
          title="退出登录"
          className={iconClass}
        >
          <LogOut className="h-4 w-4" />
        </button>
        <ChangePasswordDialog open={pwOpen} onOpenChange={setPwOpen} />
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-0.5">
      <span className="flex items-center gap-2 px-2 pb-1 text-sm font-medium text-sidebar-accent-foreground">
        <UserRound className="h-4 w-4" />
        {displayName}
      </span>
      <button type="button" onClick={() => setPwOpen(true)} className={itemClass}>
        <KeyRound className="h-4 w-4" />
        修改密码
      </button>
      <button type="button" onClick={logout} disabled={leaving} className={itemClass}>
        <LogOut className="h-4 w-4" />
        退出登录
      </button>
      <ChangePasswordDialog open={pwOpen} onOpenChange={setPwOpen} />
    </div>
  );
}
