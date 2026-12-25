// 账号列表：姓名、手机号、状态、角色、最近登录时间，以及对每个账号的操作
import {
  ActionCell,
  ActionHead,
  DataRow,
  DataTable,
  EmptyCell,
} from '@/components/layout/DataTable';
import { RowActions, type RowAction } from '@/components/layout/RowActions';
import { Badge } from '@/components/ui/badge';
import { TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import type { Account } from '@/lib/accounts-api';
import { shortTime } from '@/lib/short-time';

interface AccountTableProps {
  accounts: Account[];
  busy: boolean;
  onEdit: (account: Account) => void;
  onResetPassword: (account: Account) => void;
  onToggleRole: (account: Account) => void;
  onToggleActive: (account: Account) => void;
}

export function AccountTable(props: AccountTableProps) {
  const { accounts, busy, onEdit, onResetPassword, onToggleRole, onToggleActive } = props;
  const actionsOf = (a: Account): { primary: RowAction; more: RowAction[] } => {
    const edit = { label: '改资料', onSelect: () => onEdit(a) };
    const reset = { label: '重设密码', onSelect: () => onResetPassword(a) };
    const role = {
      label: a.role === 'admin' ? '取消管理员' : '设为管理员',
      onSelect: () => onToggleRole(a),
    };
    const active = {
      label: a.active ? '停用账号' : '启用',
      danger: a.active,
      onSelect: () => onToggleActive(a),
    };
    if (a.active) return { primary: edit, more: [reset, role, active] };
    // 停用的账号要先启用：重设密码、设为管理员对它都没有意义
    return { primary: active, more: a.role === 'admin' ? [edit, role] : [edit] };
  };
  return (
    <DataTable>
      <TableHeader>
        <TableRow>
          <TableHead className="min-w-28">姓名</TableHead>
          <TableHead>手机号</TableHead>
          <TableHead>状态</TableHead>
          <TableHead>角色</TableHead>
          <TableHead>最近登录</TableHead>
          <ActionHead />
        </TableRow>
      </TableHeader>
      <TableBody>
        {accounts.map((a) => (
          <DataRow key={a.username}>
            <TableCell className="font-medium whitespace-normal">
              {a.display_name ?? (
                <>
                  {a.username}
                  <span className="ml-1.5 text-xs font-normal text-muted-foreground">（未填姓名）</span>
                </>
              )}
            </TableCell>
            <TableCell className="tabular-nums">
              {a.phone ?? <EmptyCell />}
            </TableCell>
            <TableCell>
              <Badge
                variant="outline"
                className={
                  a.active
                    ? 'border-status-ok-border bg-status-ok-bg text-status-ok'
                    : 'border-border bg-muted text-muted-foreground'
                }
              >
                {a.active ? '启用中' : '已停用'}
              </Badge>
            </TableCell>
            <TableCell>{a.role === 'admin' ? <Badge>管理员</Badge> : '律师'}</TableCell>
            <TableCell className="text-muted-foreground">
              {a.last_login_at ? shortTime(a.last_login_at) : <EmptyCell />}
            </TableCell>
            <ActionCell>
              <RowActions name={a.display_name ?? a.username} disabled={busy} {...actionsOf(a)} />
            </ActionCell>
          </DataRow>
        ))}
      </TableBody>
    </DataTable>
  );
}
