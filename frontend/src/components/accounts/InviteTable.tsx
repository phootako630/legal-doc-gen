// 还没开通的邀请：姓名、手机号、有效期，可重新生成或作废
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
import type { Invite } from '@/lib/accounts-api';

interface InviteTableProps {
  invites: Invite[];
  busy: boolean;
  onRenew: (invite: Invite) => void;
  onRevoke: (invite: Invite) => void;
}

const HEAD = 'text-xs font-semibold text-muted-foreground';

export function InviteTable({ invites, busy, onRenew, onRevoke }: InviteTableProps) {
  return (
    <Table>
      <TableHeader className="bg-muted/60">
        <TableRow>
          <TableHead className={HEAD}>姓名</TableHead>
          <TableHead className={HEAD}>手机号</TableHead>
          <TableHead className={HEAD}>状态</TableHead>
          <TableHead className={HEAD}>有效期至</TableHead>
          <TableHead className={`${HEAD} text-right`}>操作</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {invites.map((i) => (
          <TableRow key={i.id}>
            <TableCell className="font-medium whitespace-normal">{i.display_name}</TableCell>
            <TableCell className="tabular-nums">{i.phone}</TableCell>
            <TableCell>
              <Badge variant={i.expired ? 'destructive' : 'secondary'}>
                {i.expired ? '已过期' : '待开通'}
              </Badge>
            </TableCell>
            <TableCell className="text-muted-foreground">{formatTime(i.expires_at)}</TableCell>
            <TableCell className="text-right">
              <Button variant="ghost" size="sm" disabled={busy} onClick={() => onRenew(i)}>
                重新生成
              </Button>
              <Button
                variant="ghost"
                size="sm"
                disabled={busy}
                onClick={() => onRevoke(i)}
                className="text-destructive hover:text-destructive"
              >
                作废
              </Button>
            </TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}
