// 账号列表：姓名、手机号、状态、角色、最近登录时间，以及对每个账号的操作
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table';
import { formatTime } from '@/lib/account-links';
import type { Account } from '@/lib/accounts-api';

interface AccountTableProps {
  accounts: Account[];
  busy: boolean;
  onEdit: (account: Account) => void;
  onResetPassword: (account: Account) => void;
  onToggleRole: (account: Account) => void;
  onToggleActive: (account: Account) => void;
}

const HEAD = 'text-xs font-semibold text-muted-foreground';

export function AccountTable(props: AccountTableProps) {
  const { accounts, busy, onEdit, onResetPassword, onToggleRole, onToggleActive } = props;
  return (
    <Table>
      <TableHeader className="bg-muted/60">
        <TableRow>
          <TableHead className={HEAD}>姓名</TableHead>
          <TableHead className={HEAD}>手机号</TableHead>
          <TableHead className={HEAD}>状态</TableHead>
          <TableHead className={HEAD}>角色</TableHead>
          <TableHead className={HEAD}>最近登录</TableHead>
          <TableHead className={`${HEAD} text-right`}>操作</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {accounts.map((a) => (
          <TableRow key={a.username}>
            <TableCell className="font-medium whitespace-normal">
              {a.display_name ?? (
                <>
                  {a.username}
                  <span className="ml-1.5 text-xs font-normal text-muted-foreground">（未填姓名）</span>
                </>
              )}
            </TableCell>
            <TableCell className="tabular-nums">
              {a.phone ?? <span className="text-muted-foreground">未填写</span>}
            </TableCell>
            <TableCell>
              <Badge variant={a.active ? 'secondary' : 'destructive'}>
                {a.active ? '启用中' : '已停用'}
              </Badge>
            </TableCell>
            <TableCell>{a.role === 'admin' ? <Badge>管理员</Badge> : '律师'}</TableCell>
            <TableCell className="text-muted-foreground">
              {a.last_login_at ? formatTime(a.last_login_at) : '暂无记录'}
            </TableCell>
            <TableCell className="text-right">
              <Button variant="ghost" size="sm" disabled={busy} onClick={() => onEdit(a)}>
                改资料
              </Button>
              {/* 停用的账号要先启用：重设密码、设为管理员对它都没有意义 */}
              {a.active && (
                <Button variant="ghost" size="sm" disabled={busy} onClick={() => onResetPassword(a)}>
                  重设密码
                </Button>
              )}
              {(a.active || a.role === 'admin') && (
                <Button variant="ghost" size="sm" disabled={busy} onClick={() => onToggleRole(a)}>
                  {a.role === 'admin' ? '取消管理员' : '设为管理员'}
                </Button>
              )}
              <Button
                variant="ghost"
                size="sm"
                disabled={busy}
                onClick={() => onToggleActive(a)}
                className={a.active ? 'text-destructive hover:text-destructive' : undefined}
              >
                {a.active ? '停用' : '启用'}
              </Button>
            </TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}
