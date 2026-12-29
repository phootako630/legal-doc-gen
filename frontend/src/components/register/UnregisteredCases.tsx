// 生成过起诉状、却没匹配到登记的案件：没登记过的补登记，登记过的（多半是合同编号对不上）关联已有登记。
// 同一合同有几个案件时写明件数：可能是重复做的，也可能是先后两次起诉，由管理员判断，不合并成一行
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
import { REGISTER_RETENTION_DAYS, sameContractCounts, type RegisterCase } from '@/lib/register';
import { shortTime } from '@/lib/short-time';

interface UnregisteredCasesProps {
  cases: RegisterCase[];
  busy: boolean;
  onAdd: (c: RegisterCase) => void;
  onLink: (c: RegisterCase) => void;
}

export function UnregisteredCases({ cases, busy, onAdd, onLink }: UnregisteredCasesProps) {
  const counts = sameContractCounts(cases);
  return (
    <Card>
      <CardHeader>
        <CardTitle>
          未关联登记的案件（{cases.length} 件）
        </CardTitle>
        <CardDescription>
          没登记过的，点「补登记」；登记过的，点「关联已有登记」。不处理的，这条记录最迟在起诉状生成{' '}
          {REGISTER_RETENTION_DAYS} 天后自动删除。
        </CardDescription>
        {counts.size > 0 && (
          <CardDescription>
            同一合同有多个案件的，如果是同一件事，只补登记一次；其余还在列表里的，点「关联已有登记」。
          </CardDescription>
        )}
      </CardHeader>
      <CardContent>
        <DataTable>
          <TableHeader>
            <TableRow>
              <TableHead className="min-w-40">被告</TableHead>
              <TableHead>合同编号</TableHead>
              <TableHead>经办律师</TableHead>
              <TableHead>起诉状生成时间</TableHead>
              <ActionHead />
            </TableRow>
          </TableHeader>
          <TableBody>
            {cases.map((c) => (
              <DataRow key={c.ref}>
                <TableCell className="whitespace-normal font-medium">
                  {c.defendant || '未识别被告'}
                </TableCell>
                <TableCell className="tabular-nums">
                  {c.contract_no || <EmptyCell />}
                  {counts.has(c.ref) && (
                    <span className="block text-xs text-muted-foreground">
                      同一合同共 {counts.get(c.ref)} 件
                    </span>
                  )}
                </TableCell>
                <TableCell>{c.lawyer ?? <EmptyCell />}</TableCell>
                <TableCell className="tabular-nums">
                  {c.generated_at && shortTime(c.generated_at)}
                </TableCell>
                <ActionCell>
                  <RowActions
                    name={c.defendant || '未识别被告'}
                    disabled={busy}
                    primary={{ label: '补登记', onSelect: () => onAdd(c) }}
                    second={{ label: '关联已有登记', onSelect: () => onLink(c) }}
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
