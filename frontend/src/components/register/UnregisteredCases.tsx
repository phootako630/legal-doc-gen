// 系统里生成过起诉状、登记表里却没有的案件：可以补登，或对到已有的一条登记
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
          系统里有、登记表里没有的（{cases.length} 件）
        </CardTitle>
        <CardDescription>
          这些案件生成过起诉状，但没有对上任何一条登记。可以补登，或在「⋯」里对到已有的登记；不处理的，生成{' '}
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
                    more={[{ label: '对到已有登记', onSelect: () => onLink(c) }]}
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
