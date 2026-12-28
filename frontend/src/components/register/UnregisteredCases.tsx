// 生成过起诉状、却没找到登记的案件：漏登记的补登，登记过的（多半是合同编号对不上）选择已有的那条登记
import {
  ActionCell,
  ActionHead,
  DataRow,
  DataTable,
  EmptyCell,
} from '@/components/layout/DataTable';
import { RowActions } from '@/components/layout/RowActions';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { REGISTER_RETENTION_DAYS, type RegisterCase } from '@/lib/register';
import { shortTime } from '@/lib/short-time';

interface UnregisteredCasesProps {
  cases: RegisterCase[];
  busy: boolean;
  onAdd: (c: RegisterCase) => void;
  onLink: (c: RegisterCase) => void;
}

export function UnregisteredCases({ cases, busy, onAdd, onLink }: UnregisteredCasesProps) {
  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base font-semibold">
          已生成起诉状、没找到登记的案件（{cases.length} 件）
        </CardTitle>
        <CardDescription>
          可能是漏登记，也可能是登记过、但合同编号对不上。漏登记的请补登；登记过的，在「⋯」里选择已有登记。不处理的，生成起诉状{' '}
          {REGISTER_RETENTION_DAYS} 天后自动删除。
        </CardDescription>
      </CardHeader>
      <CardContent>
        <DataTable>
          <TableHeader>
            <TableRow>
              <TableHead className="min-w-40">被告</TableHead>
              <TableHead>合同编号</TableHead>
              <TableHead>经办律师</TableHead>
              <TableHead>生成时间</TableHead>
              <ActionHead />
            </TableRow>
          </TableHeader>
          <TableBody>
            {cases.map((c) => (
              <DataRow key={c.ref}>
                <TableCell className="whitespace-normal font-medium">
                  {c.defendant || '未识别被告'}
                </TableCell>
                <TableCell className="tabular-nums">{c.contract_no || <EmptyCell />}</TableCell>
                <TableCell>{c.lawyer ?? <EmptyCell />}</TableCell>
                <TableCell className="tabular-nums">
                  {c.generated_at && shortTime(c.generated_at)}
                </TableCell>
                <ActionCell>
                  <RowActions
                    name={c.defendant || '未识别被告'}
                    disabled={busy}
                    primary={{ label: '补登', onSelect: () => onAdd(c) }}
                    more={[{ label: '选择已有登记', onSelect: () => onLink(c) }]}
                  />
                </ActionCell>
              </DataRow>
            ))}
          </TableBody>
        </DataTable>
      </CardContent>
    </Card>
  );
}
