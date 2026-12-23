// 上传后的材料确认：逐个列出系统识别的文件类型（MaterialReviewRow），并按当前选择提示缺哪些材料
import { TriangleAlert } from 'lucide-react';
import { canSplit } from '@/lib/material-split';
import { materialStatus } from '@/lib/materials';
import type { DocType, ParsedFile } from '@/lib/types';
import { MaterialReviewRow } from './MaterialReviewRow';

interface MaterialReviewProps {
  files: ParsedFile[];
  onChangeType: (index: number, type: DocType) => void;
  /** 拆分这份合并文件，或对拆出来的几份重新拆分 */
  onSplit: (material: ParsedFile) => void;
  onUndoSplit: (material: ParsedFile) => void;
}

export function MaterialReview({
  files,
  onChangeType,
  onSplit,
  onUndoSplit,
}: MaterialReviewProps) {
  const status = materialStatus(files);

  return (
    <div className="flex flex-col gap-3 rounded-lg border border-border bg-muted/30 px-4 py-3.5">
      <div>
        <p className="text-sm font-medium">请确认每份材料的类型</p>
        <p className="mt-0.5 text-xs text-muted-foreground">
          系统已自动识别，有误请在下拉框中改正，后续按所选类型读取材料。
        </p>
      </div>

      <ul className="flex flex-col gap-2">
        {files.map((f, idx) => (
          <MaterialReviewRow
            key={`${f.filename}-${idx}`}
            material={f}
            firstPart={f.origin != null && f.upload_index !== files[idx - 1]?.upload_index}
            onChangeType={(type) => onChangeType(idx, type)}
            onSplit={() => onSplit(f)}
            onUndoSplit={() => onUndoSplit(f)}
          />
        ))}
      </ul>

      {status.missing.length > 0 && (
        <p
          className={`flex items-start gap-1.5 text-xs ${
            status.canProceed ? 'text-muted-foreground' : 'text-orange-700'
          }`}
        >
          <TriangleAlert className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          <span>
            按当前选择，缺少{status.missing.join('、')}
            {status.canProceed ? '（验收报告缺失不影响开始分析）' : '，建议补充后再分析'}。
            {files.some(canSplit) && '如果它们合并在上面某一份 PDF 里，请点该文件的「拆分」；'}
            漏传的材料可直接在上方添加，已上传的不用重传。
          </span>
        </p>
      )}
    </div>
  );
}
