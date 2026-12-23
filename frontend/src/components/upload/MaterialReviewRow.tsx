// 材料确认页的一份材料：文件名、类型下拉框、没识别的页的提醒；PDF 可拆分，拆出来的几份可重新拆分或撤销
import { CircleHelp, ScanText, Scissors, TriangleAlert } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { canSplit, pageList, splitHint } from '@/lib/material-split';
import { DOC_TYPE_OPTIONS, docTypeLabel } from '@/lib/materials';
import type { DocType, ParsedFile } from '@/lib/types';
import { cn } from '@/lib/utils';

interface MaterialReviewRowProps {
  material: ParsedFile;
  /** 是合并文件拆出的第一份：重新拆分、撤销放在这一份上 */
  firstPart: boolean;
  onChangeType: (type: DocType) => void;
  onSplit: () => void;
  onUndoSplit: () => void;
}

export function MaterialReviewRow({
  material: f,
  firstPart,
  onChangeType,
  onSplit,
  onUndoSplit,
}: MaterialReviewRowProps) {
  const unknown = f.identified_type === '未知';
  const detected = f.detected_type;
  const changed = detected !== undefined && detected !== f.identified_type;
  const hint = splitHint(f);
  return (
    <li
      className={cn(
        'flex flex-col gap-1.5 rounded-md border px-3 py-2',
        unknown || hint ? 'border-amber-300 bg-amber-50' : 'border-border bg-white',
      )}
    >
      <div className="flex flex-col gap-1.5 sm:flex-row sm:items-center sm:gap-3">
        <div className="min-w-0 flex-1">
          <p className="truncate text-sm font-medium text-foreground" title={f.filename}>
            {f.filename}
          </p>
          <p className="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-xs text-muted-foreground">
            {f.origin && (
              <span>
                拆自《{f.origin.filename}》
                第 {pageList(f.origin.pages)} 页
              </span>
            )}
            {f.is_scanned && (
              <span className="inline-flex items-center gap-1">
                <ScanText className="h-3 w-3" />
                扫描件
              </span>
            )}
            {unknown && (
              <span className="inline-flex items-center gap-1 text-amber-700">
                <CircleHelp className="h-3 w-3" />
                未能识别材料类型，请选择
              </span>
            )}
            {changed && detected && (
              <span className="text-primary">已改（系统识别为「{docTypeLabel(detected)}」）</span>
            )}
          </p>
        </div>
        {canSplit(f) && (
          <Button variant={hint ? 'default' : 'outline'} size="sm" onClick={onSplit}>
            <Scissors className="h-3.5 w-3.5" />
            拆分
          </Button>
        )}
        {firstPart && (
          <>
            <Button variant="outline" size="sm" onClick={onSplit}>重新拆分</Button>
            <Button variant="outline" size="sm" onClick={onUndoSplit}>撤销拆分</Button>
          </>
        )}
        <select
          aria-label={`${f.filename} 的材料类型`}
          value={f.identified_type}
          onChange={(e) => onChangeType(e.target.value as DocType)}
          className="h-8 w-full rounded-md border border-input bg-white px-2 text-sm sm:w-auto focus-visible:ring-2 focus-visible:ring-ring/50 focus-visible:outline-none"
        >
          {DOC_TYPE_OPTIONS.map((o) => (
            <option key={o.value} value={o.value} title={o.hint}>
              {o.label}
            </option>
          ))}
        </select>
      </div>
      {[hint, f.unread_note].map(
        (text) =>
          text && (
            <p key={text} className="flex items-start gap-1.5 text-xs text-amber-800">
              <TriangleAlert className="mt-0.5 h-3.5 w-3.5 shrink-0" />
              <span>{text}。</span>
            </p>
          ),
      )}
    </li>
  );
}
