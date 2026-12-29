// 拖拽/点击上传区域，已有文件后缩成一行；支持 PDF 和 DOCX，大小限制见 lib/upload-limits.ts
import { useRef, useState, useCallback } from 'react';
import { cn } from '@/lib/utils';
import { TriangleAlert, UploadCloud } from 'lucide-react';
import { ACCEPTED_FORMATS_LABEL, MAX_TOTAL_MB } from '@/lib/upload-limits';

const ACCEPTED_TYPES = new Set([
  'application/pdf',
  'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
]);
// 与 ACCEPTED_FORMATS_LABEL（lib/upload-limits.ts）对应：改支持的格式时两处一起改
const ACCEPTED_EXT = ['.pdf', '.docx'];
const MAX_SIZE_BYTES = MAX_TOTAL_MB * 1024 * 1024;

interface FileDropzoneProps {
  onFiles: (files: File[]) => void;
  /** 已经选了文件：缩成一行，让出位置给文件列表 */
  compact: boolean;
}

export function FileDropzone({ onFiles, compact }: FileDropzoneProps) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [isDragging, setIsDragging] = useState(false);
  const [dragError, setDragError] = useState<string | null>(null);

  const validate = useCallback((rawFiles: File[]): { valid: File[]; errors: string[] } => {
    const valid: File[] = [];
    const errors: string[] = [];
    for (const f of rawFiles) {
      if (!ACCEPTED_TYPES.has(f.type)) {
        errors.push(`"${f.name}" 格式不支持，仅支持 ${ACCEPTED_FORMATS_LABEL}文件`);
      } else if (f.size === 0) {
        errors.push(`"${f.name}" 是空文件，请检查后重新上传`);
      } else if (f.size > MAX_SIZE_BYTES) {
        errors.push(`"${f.name}" 超过 ${MAX_TOTAL_MB} MB 的上限，请压缩后再上传`);
      } else {
        valid.push(f);
      }
    }
    return { valid, errors };
  }, []);

  const handleFiles = useCallback(
    (rawFiles: File[]) => {
      const { valid, errors } = validate(rawFiles);
      setDragError(errors.length > 0 ? errors.join('；') : null);
      if (valid.length > 0) onFiles(valid);
    },
    [validate, onFiles],
  );

  const onDragOver = (e: React.DragEvent) => { e.preventDefault(); setIsDragging(true); };
  const onDragLeave = () => setIsDragging(false);
  const onDrop = (e: React.DragEvent) => {
    e.preventDefault();
    setIsDragging(false);
    handleFiles(Array.from(e.dataTransfer.files));
  };
  const onInputChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    if (e.target.files) handleFiles(Array.from(e.target.files));
    e.target.value = '';
  };

  return (
    <div className="flex flex-col gap-2">
      <div
        role="button"
        tabIndex={0}
        aria-label={compact ? '继续添加文件，点击或拖拽上传' : '点击或拖拽上传文件'}
        onDragOver={onDragOver}
        onDragLeave={onDragLeave}
        onDrop={onDrop}
        onClick={() => inputRef.current?.click()}
        onKeyDown={(e) => e.key === 'Enter' && inputRef.current?.click()}
        className={cn(
          'relative flex cursor-pointer items-center rounded-lg border-2 border-dashed transition-colors duration-200 select-none outline-none focus-visible:ring-3 focus-visible:ring-ring/50',
          compact ? 'gap-3 px-4 py-3' : 'flex-col justify-center gap-4 px-6 py-12 text-center',
          isDragging
            ? 'border-primary bg-primary/5'
            : 'border-border bg-card hover:border-primary/40 hover:bg-accent/30',
        )}
      >
        {/* 上传图标 */}
        <div
          className={cn(
            'flex shrink-0 items-center justify-center rounded-full transition-colors',
            !compact && 'h-14 w-14',
            !compact && (isDragging ? 'bg-primary/10' : 'bg-muted'),
          )}
        >
          <UploadCloud
            className={cn(
              'transition-colors',
              compact ? 'h-4 w-4' : 'h-6 w-6',
              isDragging ? 'text-primary' : 'text-muted-foreground/50',
            )}
          />
        </div>

        <div className={cn(compact && 'flex flex-wrap items-baseline gap-x-3 gap-y-0.5')}>
          <p
            className={cn(
              'text-sm font-semibold transition-colors',
              isDragging ? 'text-primary' : 'text-foreground',
            )}
          >
            {isDragging ? '松开即可上传' : compact ? '继续添加文件' : '拖拽文件至此，或点击选择'}
          </p>
          <p className={cn('text-xs text-muted-foreground', !compact && 'mt-1')}>
            支持 {ACCEPTED_FORMATS_LABEL} &nbsp;·&nbsp; 合计不超过 {MAX_TOTAL_MB} MB &nbsp;·&nbsp; 合并成一份的 PDF 上传后可拆分
          </p>
        </div>

        {/* 拖拽时的高亮遮罩边框 */}
        {isDragging && (
          <div className="pointer-events-none absolute inset-0 rounded-lg ring-2 ring-primary/30" />
        )}
      </div>

      {dragError && (
        <p className="flex items-start gap-1.5 text-xs text-destructive">
          <TriangleAlert className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          {dragError}
        </p>
      )}

      <input
        ref={inputRef}
        type="file"
        multiple
        accept={ACCEPTED_EXT.join(',')}
        aria-label="选择案件文件"
        className="hidden"
        onChange={onInputChange}
      />
    </div>
  );
}
