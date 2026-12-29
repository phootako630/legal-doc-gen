// 「我的案件」的表格：被告、项目（工程地点）、发起时间、状态、几天后清除；最后一天标红并写明时间；能交定稿的案件有定稿入口
import { useState } from 'react';
import {
  ActionCell,
  ActionHead,
  DataRow,
  DataTable,
  EmptyCell,
} from '@/components/layout/DataTable';
import { RowActions } from '@/components/layout/RowActions';
import { Badge } from '@/components/ui/badge';
import { TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { CASE_STATUS_LABEL, caseName, purgeInfo } from '@/lib/case-list';
import { finalDraftView } from '@/lib/final-draft';
import { shortTime } from '@/lib/short-time';
import type { CaseSummary } from '@/lib/types';
import { cn } from '@/lib/utils';
import { FinalDraftDialog } from './FinalDraftDialog';

/** 要律师留意的状态才用徽章，其余写普通文字 */
const BADGE_CLASS: Partial<Record<CaseSummary['status'], string>> = {
  pending: 'border-status-conflict-border bg-status-conflict-bg text-status-conflict',
  failed: 'border-status-missing-border bg-status-missing-bg text-status-missing',
  unreadable: 'border-border bg-muted text-muted-foreground',
};

function CaseStatus({ status }: { status: CaseSummary['status'] }) {
  const badge = BADGE_CLASS[status];
  const label = CASE_STATUS_LABEL[status];
  if (!badge) return label;
  return (
    <Badge variant="outline" className={badge}>
      {label}
    </Badge>
  );
}

function statusHint(c: CaseSummary): string | null {
  if (c.status === 'failed') return c.can_reanalyze ? null : '请重新上传材料';
  if (c.status === 'unreadable') return '请稍后刷新';
  return c.changed_since_generated ? '之后又改过，请重新生成' : null;
}

/** 正在对哪个案件做什么 */
export interface CaseAction {
  runId: string;
  action: 'open' | 'reanalyze';
}

interface CaseTableProps {
  cases: CaseSummary[];
  /** 正在打开、正在提交重新分析的案件：等它有了结果再点别的 */
  busy: CaseAction | null;
  onOpen: (runId: string) => void;
  onReanalyze: (runId: string) => void;
  /** 定稿交上、撤回后，重新读取列表 */
  onDraftChanged: () => void;
}

export function CaseTable({ cases, busy, onOpen, onReanalyze, onDraftChanged }: CaseTableProps) {
  const now = Date.now();
  const [draftOf, setDraftOf] = useState<string | null>(null);
  const drafting = cases.find((c) => c.run_id === draftOf);
  const actionsOf = (c: CaseSummary) => {
    const pending = (action: CaseAction['action']) =>
      busy?.runId === c.run_id && busy.action === action;
    const open = { label: '打开', pending: pending('open'), onSelect: () => onOpen(c.run_id) };
    const reanalyze = {
      label: '重新分析',
      pending: pending('reanalyze'),
      onSelect: () => onReanalyze(c.run_id),
    };
    const draft = finalDraftView(c.final_draft);
    const drafts = draft ? [{ label: draft.entry, onSelect: () => setDraftOf(c.run_id) }] : [];
    return c.can_reanalyze
      ? { primary: reanalyze, more: [open, ...drafts] }
      : { primary: open, more: drafts };
  };
  return (
    <>
      <DataTable className="min-w-240 table-fixed">
        <TableHeader>
          <TableRow>
            <TableHead className="w-[26%]">被告</TableHead>
            <TableHead>项目（工程地点）</TableHead>
            <TableHead className="w-36">发起时间</TableHead>
            <TableHead className="w-40">状态</TableHead>
            <TableHead className="w-32">清除时间</TableHead>
            <ActionHead className="w-40" />
          </TableRow>
        </TableHeader>
        <TableBody>
          {cases.map((c) => {
            const { name, hint } = caseName(c);
            const purge = purgeInfo(c.expires_at, now);
            const reminder = statusHint(c);
            const draftHint = finalDraftView(c.final_draft)?.listHint;
            return (
              <DataRow key={c.run_id} onOpen={busy ? undefined : () => onOpen(c.run_id)}>
                <TableCell className="whitespace-normal break-words">
                  <p className={cn('font-medium', !c.defendant_name && 'text-muted-foreground')}>{name}</p>
                  {hint && <p className="mt-0.5 text-xs text-muted-foreground">材料：{hint}</p>}
                </TableCell>
                <TableCell className="whitespace-normal break-words">
                  {c.project_site ?? <EmptyCell />}
                </TableCell>
                {/* 不是今年的带年份，一行放不下，要能换行 */}
                <TableCell className="whitespace-normal tabular-nums text-muted-foreground">
                  {shortTime(c.created_at)}
                </TableCell>
                <TableCell className="whitespace-normal">
                  <CaseStatus status={c.status} />
                  {reminder && <p className="mt-1 text-xs text-muted-foreground">{reminder}</p>}
                  {draftHint && <p className="mt-1 text-xs text-muted-foreground">{draftHint}</p>}
                </TableCell>
                <TableCell
                  className={cn(
                    'tabular-nums',
                    purge.lastDay ? 'font-medium text-destructive' : 'text-muted-foreground',
                  )}
                >
                  {purge.text}
                </TableCell>
                <ActionCell>
                  <RowActions name={name} disabled={busy !== null} {...actionsOf(c)} />
                </ActionCell>
              </DataRow>
            );
          })}
        </TableBody>
      </DataTable>
      {drafting && (
        <FinalDraftDialog
          key={drafting.run_id}
          runId={drafting.run_id}
          name={caseName(drafting).name}
          current={drafting.final_draft}
          onChanged={onDraftChanged}
          onClose={() => setDraftOf(null)}
        />
      )}
    </>
  );
}
