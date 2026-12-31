// 预览页右侧的提醒面板：起诉状里缺失 / 冲突 / 待核实各有几处，兼作颜色图例；有缺失时逐条列出是哪一栏、为什么留空
// （#422，只在这里显示，不进起诉状），并提示返回修改或下载后补充
import { TriangleAlert } from 'lucide-react';
import { Notice } from '@/components/layout/Notice';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { cn } from '@/lib/utils';
import type { ComplaintMarks, MissingNote } from '@/lib/complaint-marks';
import { MissingList } from './MissingList';

const ROWS: { key: keyof ComplaintMarks; label: string; hint: string; swatch: string }[] = [
  { key: 'missing', label: '缺失', hint: '标为【待补充】', swatch: 'bg-red-100 ring-red-200' },
  { key: 'conflict', label: '冲突', hint: '材料或数据对不上', swatch: 'bg-orange-100 ring-orange-200' },
  {
    key: 'uncertain',
    label: '待核实',
    hint: '带 ⚠️，OCR 识别或系统推定',
    swatch: 'bg-amber-100 ring-amber-200',
  },
];

interface PreviewMarksPanelProps {
  marks: ComplaintMarks;
  /** 【待补充】逐条是哪一栏、为什么留空；旧后端没有给时为空，只显示处数 */
  missing: MissingNote[];
}

export function PreviewMarksPanel({ marks, missing }: PreviewMarksPanelProps) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>下载前请核对</CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        <ul className="flex flex-col divide-y divide-border">
          {ROWS.map((r) => (
            <li key={r.key}>
              <div className="flex items-center gap-2 py-2">
                <span className={cn('h-3 w-3 shrink-0 rounded-sm ring-1', r.swatch)} aria-hidden />
                <span className="flex-1 text-sm">
                  {r.label}
                  <span className="ml-1.5 text-xs text-muted-foreground">{r.hint}</span>
                </span>
                <span
                  className={cn(
                    'text-sm font-semibold tabular-nums',
                    marks[r.key] === 0 && 'text-muted-foreground',
                  )}
                >
                  {marks[r.key]} 处
                </span>
              </div>
              {r.key === 'missing' && missing.length > 0 && <MissingList notes={missing} />}
            </li>
          ))}
        </ul>
        {marks.missing > 0 && (
          <Notice
            tone="error"
            dense
            role="note"
            icon={<TriangleAlert className="size-3.5" />}
            className="text-xs"
          >
            仍有 {marks.missing} 处未填写，请返回修改或在下载后手动补充。
          </Notice>
        )}
        {/* 系统填入（无边框浅黄）与待核实（带边框、带 ⚠️）颜色相近，这里单独给色块对照 */}
        <p className="flex items-center gap-2 text-xs text-muted-foreground">
          <span className="h-3 w-3 shrink-0 rounded-sm bg-yellow-100" aria-hidden />
          无边框浅黄底为系统填入的内容，请逐项核对。
        </p>
      </CardContent>
    </Card>
  );
}
