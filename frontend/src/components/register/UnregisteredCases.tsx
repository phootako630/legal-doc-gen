// 系统里生成过起诉状、登记表里却没有的案件：可以补登，或对到已有的一条登记
import { Button } from '@/components/ui/button';
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table';
import { formatDateTime, type RegisterCase } from '@/lib/register';

interface UnregisteredCasesProps {
  cases: RegisterCase[];
  busy: boolean;
  onAdd: (c: RegisterCase) => void;
  onLink: (c: RegisterCase) => void;
}

export function UnregisteredCases({ cases, busy, onAdd, onLink }: UnregisteredCasesProps) {
  return (
    <div className="overflow-hidden rounded-lg border border-border">
      <Table>
        <TableHeader className="bg-muted/60">
          <TableRow>
            <TableHead className="pl-4">被告</TableHead>
            <TableHead>合同编号</TableHead>
            <TableHead>经办律师</TableHead>
            <TableHead>生成时间</TableHead>
            <TableHead aria-label="操作" />
          </TableRow>
        </TableHeader>
        <TableBody>
          {cases.map((c) => (
            <TableRow key={c.ref}>
              <TableCell className="whitespace-normal pl-4 font-medium">
                {c.defendant || '未识别被告'}
              </TableCell>
              <TableCell className="tabular-nums">{c.contract_no || '（空）'}</TableCell>
              <TableCell>{c.lawyer ?? '—'}</TableCell>
              <TableCell className="tabular-nums">
                {c.generated_at && formatDateTime(c.generated_at)}
              </TableCell>
              <TableCell className="space-x-2 pr-4 text-right">
                <Button size="sm" variant="outline" disabled={busy} onClick={() => onAdd(c)}>
                  补登
                </Button>
                <Button size="sm" variant="outline" disabled={busy} onClick={() => onLink(c)}>
                  对到已有登记
                </Button>
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  );
}
