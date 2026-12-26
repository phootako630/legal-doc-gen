// 「我的案件」页的「待补传定稿」（#453）：已到期、还没交定稿的案件。案件内容已清除，只显示被告、项目和生成时间，
// 不能打开；可以补传、标记未修改，或从这里去掉。没有要补传的不显示；没列全、没取到时显示并说明
import { useState } from 'react';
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
import type { PendingDraftsState } from '@/hooks/usePendingDrafts';
import { showsPending } from '@/lib/final-draft';
import { shortTime } from '@/lib/short-time';
import type { ExpiredCase, FinalDraft } from '@/lib/types';
import { DismissDraftDialog } from './DismissDraftDialog';
import { FinalDraftDialog } from './FinalDraftDialog';

const NOT_SUBMITTED: FinalDraft = { status: 'none', at: null };

const nameOf = (c: ExpiredCase) => c.defendant || '未识别被告';

interface PendingDraftsProps extends PendingDraftsState {
  /** 「我的案件」列表也没读到 */
  offline: boolean;
}

export function PendingDrafts({ data, error, remove, offline }: PendingDraftsProps) {
  // 记下整个案件：交上后它就不在列表里了，窗口还要接着显示「已收到」
  const [opened, setOpened] = useState<{ kind: 'submit' | 'dismiss'; case: ExpiredCase } | null>(null);
  const close = () => setOpened(null);
  const rows = data?.cases ?? [];
  return (
    <>
      {showsPending(data, error, offline) && (
        <Card>
          <CardHeader>
            <CardTitle className="text-base font-semibold">
              待补传定稿{rows.length > 0 && `（${rows.length} 件）`}
            </CardTitle>
            {rows.length > 0 && (
              <CardDescription>
                这些案件已到期，不能再打开，但还可以补传定稿；不打算交的可以去掉。
              </CardDescription>
            )}
          </CardHeader>
          <CardContent className="space-y-3">
            {error && (
              <p role="alert" className="text-sm text-destructive">
                {error}。{data ? '下面可能不是最新的，' : ''}请稍后刷新。
              </p>
            )}
            {!error && data && !data.complete && (
              <p
                role="alert"
                className="rounded-lg border border-status-review-border bg-status-review-bg px-4 py-3 text-sm"
              >
                有到期案件暂时读不出来，没有列全，请稍后刷新。
              </p>
            )}
            {rows.length > 0 && (
              <DataTable className="min-w-200 table-fixed">
                <TableHeader>
                  <TableRow>
                    <TableHead className="w-[34%]">被告</TableHead>
                    <TableHead>项目（工程地点）</TableHead>
                    <TableHead className="w-44">首次生成时间</TableHead>
                    <ActionHead className="w-40" />
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {rows.map((c) => (
                    <DataRow key={c.run_id}>
                      <TableCell className="font-medium break-words whitespace-normal">
                        {nameOf(c)}
                      </TableCell>
                      <TableCell className="break-words whitespace-normal">
                        {c.project_site || <EmptyCell />}
                      </TableCell>
                      <TableCell className="whitespace-normal text-muted-foreground tabular-nums">
                        {c.generated_at === null ? <EmptyCell /> : shortTime(c.generated_at)}
                      </TableCell>
                      <ActionCell>
                        <RowActions
                          name={nameOf(c)}
                          disabled={false}
                          primary={{
                            label: '补传定稿',
                            onSelect: () => setOpened({ kind: 'submit', case: c }),
                          }}
                          more={[
                            {
                              label: '从列表去掉',
                              danger: true,
                              onSelect: () => setOpened({ kind: 'dismiss', case: c }),
                            },
                          ]}
                        />
                      </ActionCell>
                    </DataRow>
                  ))}
                </TableBody>
              </DataTable>
            )}
          </CardContent>
        </Card>
      )}
      {opened?.kind === 'submit' && (
        <FinalDraftDialog
          late
          runId={opened.case.run_id}
          name={nameOf(opened.case)}
          current={NOT_SUBMITTED}
          onChanged={() => remove(opened.case.run_id)}
          onClose={close}
        />
      )}
      {opened?.kind === 'dismiss' && (
        <DismissDraftDialog
          runId={opened.case.run_id}
          name={nameOf(opened.case)}
          onDismissed={() => remove(opened.case.run_id)}
          onClose={close}
        />
      )}
    </>
  );
}
