// 「我的案件」的表格：被告、项目（工程地点）、发起时间、状态、几天后清除；最后一天标红并写明时间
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
import { CASE_STATUS_LABEL, caseName, formatCaseTime, purgeInfo } from '@/lib/case-list';
import type { CaseSummary } from '@/lib/types';
import { cn } from '@/lib/utils';
import { Loader2 } from 'lucide-react';

const STATUS_CLASS: Record<CaseSummary['status'], string> = {
  analyzing: 'border-sky-200 bg-sky-50 text-sky-700',
  pending: 'border-status-conflict-border bg-status-conflict-bg text-status-conflict',
  review: 'border-status-review-border bg-status-review-bg text-status-review',
  generated: 'border-status-ok-border bg-status-ok-bg text-status-ok',
  failed: 'border-status-missing-border bg-status-missing-bg text-status-missing',
  unreadable: 'border-border bg-muted text-muted-foreground',
};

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
}

export function CaseTable({ cases, busy, onOpen, onReanalyze }: CaseTableProps) {
  const now = Date.now();
  const spinner = (runId: string, action: CaseAction['action']) =>
    busy?.runId === runId && busy.action === action ? (
      <Loader2 className="h-3.5 w-3.5 animate-spin" />
    ) : null;
  return (
    <div className="overflow-hidden rounded-lg border border-border">
      <Table className="table-fixed">
        <TableHeader className="bg-muted/60">
          <TableRow>
            <TableHead className="w-[26%] pl-4">被告</TableHead>
            <TableHead>项目（工程地点）</TableHead>
            <TableHead className="w-32">发起时间</TableHead>
            <TableHead className="w-40">状态</TableHead>
            <TableHead className="w-36">清除时间</TableHead>
            <TableHead className="w-44" aria-label="操作" />
          </TableRow>
        </TableHeader>
        <TableBody>
          {cases.map((c) => {
            const { name, hint } = caseName(c);
            const purge = purgeInfo(c.expires_at, now);
            const reminder = statusHint(c);
            return (
              <TableRow key={c.run_id}>
                <TableCell className="whitespace-normal break-words pl-4">
                  <p className={cn('font-medium', !c.defendant_name && 'text-muted-foreground')}>{name}</p>
                  {hint && <p className="mt-0.5 text-xs text-muted-foreground">材料：{hint}</p>}
                </TableCell>
                <TableCell className="whitespace-normal break-words">
                  {c.project_site ?? <span className="text-muted-foreground">—</span>}
                </TableCell>
                <TableCell className="tabular-nums text-muted-foreground">
                  {formatCaseTime(c.created_at)}
                </TableCell>
                <TableCell className="whitespace-normal">
                  <Badge variant="outline" className={STATUS_CLASS[c.status]}>
                    {CASE_STATUS_LABEL[c.status]}
                  </Badge>
                  {reminder && <p className="mt-1 text-xs text-muted-foreground">{reminder}</p>}
                </TableCell>
                <TableCell
                  className={cn(
                    'tabular-nums',
                    purge.lastDay ? 'font-medium text-destructive' : 'text-muted-foreground',
                  )}
                >
                  {purge.text}
                </TableCell>
                <TableCell className="space-x-2 pr-4 text-right">
                  {c.can_reanalyze && (
                    <Button
                      size="sm"
                      aria-label={`重新分析：${name}`}
                      disabled={busy !== null}
                      onClick={() => onReanalyze(c.run_id)}
                    >
                      {spinner(c.run_id, 'reanalyze')}
                      重新分析
                    </Button>
                  )}
                  <Button
                    size="sm"
                    variant="outline"
                    aria-label={`打开案件：${name}`}
                    disabled={busy !== null}
                    onClick={() => onOpen(c.run_id)}
                  >
                    {spinner(c.run_id, 'open')}
                    打开
                  </Button>
                </TableCell>
              </TableRow>
            );
          })}
        </TableBody>
      </Table>
    </div>
  );
}
