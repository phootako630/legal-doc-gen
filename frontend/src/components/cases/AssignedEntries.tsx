// 「我的案件」页最上方：管理员分给本人的起诉要求（#413），除了点「已收到」（#438）只能看。没完成的在前，
// 做完的收起来；没有分给本人的就不显示
import { useMemo, useRef, useState } from 'react';
import { DataRow, DataTable } from '@/components/layout/DataTable';
import { Progress, Received, StatusBadge } from '@/components/register/EntryCells';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import type { MyEntriesState } from '@/hooks/useMyEntries';
import { myStatusLabel, splitEntries, type MyEntry } from '@/lib/my-entries';
import { acknowledgeEntry } from '@/lib/my-entries-api';
import { messageOf } from '@/lib/request';
import { defendantIndex, ownHint, type DefendantIndex } from '@/lib/same-defendant';
import { cn } from '@/lib/utils';

interface EntryRowsProps {
  entries: MyEntry[];
  /** 只比分给本人的 */
  defendants: DefendantIndex<MyEntry>;
  today: string;
  busy: boolean;
  onReceive: (entry: MyEntry) => void;
}

function SameDefendantHint({ others }: { others: MyEntry[] }) {
  if (!others.length) return null;
  return <span className="block text-xs font-normal text-status-review">{ownHint(others)}</span>;
}

function EntryRows({ entries, defendants, today, busy, onReceive }: EntryRowsProps) {
  return entries.map((e) => (
    <DataRow key={e.id} overdue={e.overdue}>
      <TableCell className="whitespace-normal break-words font-medium">
        {e.defendant}
        <SameDefendantHint others={defendants.unfinishedOthers(e)} />
      </TableCell>
      <TableCell className="whitespace-normal break-words tabular-nums">{e.contract_no}</TableCell>
      <TableCell className="tabular-nums">
        <Received day={e.received_on} today={today} overdue={e.overdue} />
      </TableCell>
      <TableCell>
        <div className="flex flex-col items-start gap-1">
          <StatusBadge status={e.status} label={myStatusLabel(e.status)} />
          {e.by_other && <span className="text-xs text-muted-foreground">由其他律师办理</span>}
          {e.awaiting_receipt && (
            <Button
              size="xs"
              variant="outline"
              disabled={busy}
              onClick={() => onReceive(e)}
              aria-label={`已收到：${e.defendant}`}
            >
              已收到
            </Button>
          )}
          {e.status === 'not_started' && !e.awaiting_receipt && (
            <span className="text-xs text-muted-foreground">已确认收到</span>
          )}
        </div>
      </TableCell>
      <TableCell className="tabular-nums"><Progress entry={e} today={today} /></TableCell>
    </DataRow>
  ));
}

export function AssignedEntries({ data, error, reload }: MyEntriesState) {
  const [showFinished, setShowFinished] = useState(false);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<{ text: string; failed: boolean } | null>(null);
  const resultLine = useRef<HTMLSpanElement>(null);
  const { unfinished, finished } = splitEntries(data?.entries ?? []);
  const defendants = useMemo(() => defendantIndex(data?.entries ?? []), [data]);
  const total = unfinished.length + finished.length;
  // 一次都没取到时不知道有没有，要说明，免得律师以为没有
  if (total === 0 && (data || !error) && !result?.failed) return null;

  const receive = async (e: MyEntry) => {
    setBusy(true);
    try {
      await acknowledgeEntry(e.id);
      setResult({ text: `已告诉管理员您收到了「${e.defendant}」。`, failed: false });
    } catch (err) {
      setResult({ text: `「${e.defendant}」：${messageOf(err)}。`, failed: true });
    }
    await reload(); // 失败多半是刚被改派：列表换成最新的
    setBusy(false);
    resultLine.current?.focus(); // 点过的按钮不在了，焦点要有去处
  };
  const row = {
    defendants,
    today: data?.today ?? '',
    busy,
    onReceive: (e: MyEntry) => void receive(e),
  };
  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base font-semibold">分给我的起诉要求</CardTitle>
        <CardDescription>
          分错了请告诉管理员。状态只说明系统里做没做过，不代表已经起诉或立案。
        </CardDescription>
        {/* 这一段平时是操作提示，出错、点过「已收到」时换成对应的话；两样都有时接着写，不另起一行，
            表格不跳动（窗口窄、一行放不下时会折行） */}
        <p className="text-sm">
          {!error && !result && (
            <span className="text-muted-foreground">看到后请点「已收到」。</span>
          )}
          {/* 一直在页面上，内容变了读屏才会念 */}
          <span
            ref={resultLine}
            role="status"
            tabIndex={-1}
            className={cn('outline-none', result?.failed && 'text-destructive', !result && 'sr-only')}
          >
            {result?.text}
          </span>
          {error && (
            <span role="alert" className="text-destructive">
              {error}。{data ? '下面可能不是最新的，' : ''}请稍后刷新。
            </span>
          )}
        </p>
      </CardHeader>
      <CardContent className="space-y-3">
        {!error && data && !data.synced && (
          <p role="alert" className="rounded-lg border border-status-review-border bg-status-review-bg px-4 py-3 text-sm">
            有案件的最新情况暂时读不出来，下面的状态可能不是最新的，请稍后刷新。
          </p>
        )}
        {data && total > 0 && unfinished.length === 0 && (
          <p className="text-sm text-muted-foreground">分给您的都已完成。</p>
        )}
        {data && (unfinished.length > 0 || showFinished) && (
          <DataTable className="min-w-200 table-fixed">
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
              <EntryRows entries={unfinished} {...row} />
              {showFinished && <EntryRows entries={finished} {...row} />}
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
