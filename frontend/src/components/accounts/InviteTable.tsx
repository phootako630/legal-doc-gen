// 还没开通的邀请：姓名、手机号、有效期，可重新生成或作废
import { DataTable } from '@/components/layout/DataTable';
import { RowActions } from '@/components/layout/RowActions';
import { Badge } from '@/components/ui/badge';
import { TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import type { Invite } from '@/lib/accounts-api';
import { shortTime } from '@/lib/short-time';

interface InviteTableProps {
  invites: Invite[];
  busy: boolean;
  onRenew: (invite: Invite) => void;
  onRevoke: (invite: Invite) => void;
}

export function InviteTable({ invites, busy, onRenew, onRevoke }: InviteTableProps) {
  return (
    <DataTable>
      <TableHeader>
        <TableRow>
          <TableHead>姓名</TableHead>
          <TableHead>手机号</TableHead>
          <TableHead>状态</TableHead>
          <TableHead>有效期至</TableHead>
          <TableHead className="text-right">操作</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {invites.map((i) => (
          <TableRow key={i.id}>
            <TableCell className="font-medium whitespace-normal">{i.display_name}</TableCell>
            <TableCell className="tabular-nums">{i.phone}</TableCell>
            <TableCell>
              <Badge
                variant="outline"
                className={
                  i.expired
                    ? 'border-status-missing-border bg-status-missing-bg text-status-missing'
                    : 'border-sky-200 bg-sky-50 text-sky-700'
                }
              >
                {i.expired ? '已过期' : '待开通'}
              </Badge>
            </TableCell>
            <TableCell className="text-muted-foreground">{shortTime(i.expires_at)}</TableCell>
            <TableCell>
              <RowActions
                name={i.display_name}
                disabled={busy}
                primary={{ label: '重新生成', onSelect: () => onRenew(i) }}
                more={[{ label: '作废邀请', danger: true, onSelect: () => onRevoke(i) }]}
              />
            </TableCell>
          </TableRow>
        ))}
      </TableBody>
    </DataTable>
  );
}
