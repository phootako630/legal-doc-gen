// 「我的案件」页最上方：管理员分给本人的起诉要求（#413），只能看。没完成的在前，做完的收起来；没有分给本人的就不显示
import { useState } from 'react';
import { DataTable } from '@/components/layout/DataTable';
import { Progress, Received, StatusBadge } from '@/components/register/EntryCells';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import type { MyEntriesState } from '@/hooks/useMyEntries';
import { myStatusLabel, splitEntries, type MyEntry } from '@/lib/my-entries';
import { OVERDUE_DAYS } from '@/lib/register';

function EntryRows({ entries, today }: { entries: MyEntry[]; today: string }) {
  return entries.map((e) => (
    <TableRow key={e.id} className={e.overdue ? 'bg-red-50 hover:bg-red-50' : undefined}>
      <TableCell className="whitespace-normal break-words font-medium">{e.defendant}</TableCell>
      <TableCell className="whitespace-normal break-words tabular-nums">{e.contract_no}</TableCell>
      <TableCell className="tabular-nums">
        <Received day={e.received_on} today={today} overdue={e.overdue} />
      </TableCell>
      <TableCell>
        <div className="flex flex-col items-start gap-1">
          <StatusBadge status={e.status} label={myStatusLabel(e.status)} />
          {e.by_other && <span className="text-xs text-muted-foreground">由其他律师办理</span>}
        </div>
      </TableCell>
      <TableCell className="tabular-nums"><Progress entry={e} today={today} /></TableCell>
    </TableRow>
  ));
}

export function AssignedEntries({ data, error }: Pick<MyEntriesState, 'data' | 'error'>) {
  const [showFinished, setShowFinished] = useState(false);
  const { unfinished, finished } = splitEntries(data?.entries ?? []);
  const total = unfinished.length + finished.length;
  // 一次都没取到时不知道有没有，要说明，免得律师以为没有
  if (total === 0 && (data || !error)) return null;
  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base font-semibold">分给我的起诉要求</CardTitle>
        <CardDescription>
          管理员收到要求起诉的邮件后分给您的。上传这个案件的材料并分析后，状态会按合同编号自动更新；分错了请告诉管理员。状态只说明系统里做没做过，不代表已经起诉或立案。收到超过{' '}
          {OVERDUE_DAYS} 天还没开始的标红。
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-3">
        {error && (
          <p role="alert" className="text-sm text-destructive">
            {error}。{data ? '下面可能不是最新的，' : ''}请稍后刷新。
          </p>
        )}
        {!error && data && !data.synced && (
          <p role="alert" className="rounded-lg border border-status-review-border bg-status-review-bg px-4 py-3 text-sm">
            有案件的最新情况暂时读不出来，下面的状态可能不是最新的，请稍后刷新。
          </p>
        )}
        {data && total > 0 && unfinished.length === 0 && (
          <p className="text-sm text-muted-foreground">分给您的都已完成。</p>
        )}
        {data && (unfinished.length > 0 || showFinished) && (
          <DataTable className="table-fixed">
            <TableHeader>
              <TableRow>
                <TableHead>被告</TableHead>
                <TableHead className="w-40">合同编号</TableHead>
                <TableHead className="w-32">收到邮件</TableHead>
                <TableHead className="w-36">状态</TableHead>
                <TableHead className="w-48">进展</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              <EntryRows entries={unfinished} today={data.today} />
              {showFinished && <EntryRows entries={finished} today={data.today} />}
            </TableBody>
          </DataTable>
        )}
        {finished.length > 0 && (
          <Button
            size="sm"
            variant="outline"
            aria-expanded={showFinished}
            onClick={() => setShowFinished(!showFinished)}
          >
            {showFinished ? '收起已完成的' : `查看已完成的 ${finished.length} 件`}
          </Button>
        )}
      </CardContent>
    </Card>
  );
}
