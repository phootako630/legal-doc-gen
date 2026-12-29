// 上传页文件表的一行：文件名、大小、移除；读完后加上材料类型下拉框和拆分。拆分过的文件，拆出的各份列在它下面，
// 各选各的类型，重新拆分、撤销、移除对着整个文件
import type { ReactNode } from 'react';
import { CircleHelp, FileText, ScanText, Scissors, TriangleAlert, X } from 'lucide-react';
import { NativeSelect } from '@/components/layout/NativeSelect';
import { Button } from '@/components/ui/button';
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip';
import { canSplit, pageList, splitHint } from '@/lib/material-split';
import {
  DOC_TYPE_OPTIONS,
  docTypeLabel,
  typeChanged,
  typeUnrecognized,
  unrecognizedNote,
} from '@/lib/materials';
import type { DocType, ParsedFile } from '@/lib/types';
import { formatFileSize } from '@/lib/upload-limits';
import { rowName, type UploadRow } from '@/lib/upload-rows';
import { cn } from '@/lib/utils';

interface MaterialRowProps {
  row: UploadRow;
  /** 已经传过一次：这时还没传的是补传的文件，要写明 */
  uploaded: boolean;
  /** 「合同」不止一份，类型是合同的几行标黄 */
  checkContracts: boolean;
  onRemove: (file: File) => void;
  onChangeType: (index: number, type: DocType) => void;
  onSplit: (material: ParsedFile) => void;
  onUndoSplit: (material: ParsedFile) => void;
}

/** 名称和说明在左，操作在右；窄屏放不下时操作换到下一行 */
function Line({ name, notes, children }: { name: string; notes: ReactNode; children: ReactNode }) {
  return (
    <div className="flex flex-wrap items-center justify-end gap-x-3 gap-y-2">
      <div className="min-w-0 flex-1 basis-40">
        <p className="truncate text-sm font-medium text-foreground" title={name}>{name}</p>
        <p className="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-xs text-muted-foreground">
          {notes}
        </p>
      </div>
      <div className="flex max-w-full flex-wrap items-center justify-end gap-2">{children}</div>
    </div>
  );
}

/** 一份材料的情况：扫描件、没认出类型、律师改过类型 */
function MaterialNotes({ material: m }: { material: ParsedFile }) {
  const unrecognized = unrecognizedNote(m);
  return (
    <>
      {m.is_scanned && (
        <span className="inline-flex items-center gap-1">
          <ScanText className="h-3.5 w-3.5" />
          扫描件
        </span>
      )}
      {unrecognized && (
        <span className="inline-flex items-start gap-1 text-status-review">
          <CircleHelp className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          {unrecognized}
        </span>
      )}
      {m.detected_type && typeChanged(m) && (
        <span className="text-primary">已改（系统识别为「{docTypeLabel(m.detected_type)}」）</span>
      )}
    </>
  );
}

function TypeSelect({ material: m, onChange }: {
  material: ParsedFile;
  onChange: (type: DocType) => void;
}) {
  return (
    <NativeSelect
      aria-label={`${m.filename} 的材料类型`}
      value={m.identified_type}
      onChange={(e) => onChange(e.target.value as DocType)}
    >
      {DOC_TYPE_OPTIONS.map((o) => (
        <option key={o.value} value={o.value} title={o.hint}>
          {o.label}
        </option>
      ))}
    </NativeSelect>
  );
}

/** 要律师留意的：该拆分没拆、有没识别的页 */
function Hints({ material: m }: { material: ParsedFile }) {
  return [splitHint(m), m.unread_note].map(
    (text) =>
      text && (
        <p key={text} className="flex items-start gap-1.5 text-xs text-status-review">
          <TriangleAlert className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          <span>{text}。</span>
        </p>
      ),
  );
}

/** 多数文件用不上拆分：系统提示要拆时才加边框 */
function SplitButton({ suggested, onClick }: { suggested: boolean; onClick: () => void }) {
  return (
    <Tooltip>
      <TooltipTrigger
        render={<Button variant={suggested ? 'outline' : 'ghost'} size="sm" onClick={onClick} />}
      >
        <Scissors />
        拆分
      </TooltipTrigger>
      <TooltipContent>
        几份材料合在这一个 PDF 里时，点这里按页拆成几份，分别选类型。
      </TooltipContent>
    </Tooltip>
  );
}

export function MaterialRow(props: MaterialRowProps) {
  const { row, uploaded, checkContracts, onRemove, onChangeType, onSplit, onUndoSplit } = props;
  const { file, status, parts } = row;
  const name = rowName(row);
  const first = parts[0]?.material;
  const isSplit = first?.origin != null;
  const whole = isSplit ? undefined : parts[0];
  const attention = parts.some(
    ({ material: m }) =>
      typeUnrecognized(m) || splitHint(m) || (checkContracts && m.identified_type === '合同'),
  );

  return (
    <li className={cn('flex gap-2 px-3 py-2', attention && 'bg-status-review-bg')}>
      <span className="flex h-lh shrink-0 items-center text-sm text-muted-foreground">
        <FileText className="h-4 w-4" />
      </span>
      <div className="flex min-w-0 flex-1 flex-col gap-2">
        <Line
          name={name}
          notes={
            <>
              {file && <span>{formatFileSize(file.size)}</span>}
              {uploaded && status === 'waiting' && <span>还没上传</span>}
              {uploaded && status === 'sending' && <span>正在上传</span>}
              {status === 'unread' && (
                <span className="text-status-missing">没有读出内容，原因见下方</span>
              )}
              {isSplit && <span>已拆成 {parts.length} 份</span>}
              {whole && <MaterialNotes material={whole.material} />}
            </>
          }
        >
          {whole && canSplit(whole.material) && (
            <SplitButton
              suggested={splitHint(whole.material) !== null}
              onClick={() => onSplit(whole.material)}
            />
          )}
          {isSplit && (
            <>
              <Button variant="outline" size="sm" onClick={() => onSplit(first)}>重新拆分</Button>
              <Button variant="outline" size="sm" onClick={() => onUndoSplit(first)}>撤销拆分</Button>
            </>
          )}
          {whole && (
            <TypeSelect
              material={whole.material}
              onChange={(type) => onChangeType(whole.index, type)}
            />
          )}
          {file && (
            <Button
              variant="ghost"
              size="icon-sm"
              aria-label={`删除 ${name}`}
              onClick={() => onRemove(file)}
              className="text-muted-foreground hover:bg-destructive/10 hover:text-destructive"
            >
              <X />
            </Button>
          )}
        </Line>
        {whole && <Hints material={whole.material} />}
        {isSplit &&
          parts.map(({ material: m, index }) => (
            <div key={index} className="flex flex-col gap-1.5">
              <Line
                name={m.filename}
                notes={
                  <>
                    {m.origin && <span>第 {pageList(m.origin.pages)} 页</span>}
                    <MaterialNotes material={m} />
                  </>
                }
              >
                <TypeSelect material={m} onChange={(type) => onChangeType(index, type)} />
                {/* 与上面一行的删除按钮同宽，下拉框上下对齐 */}
                <span aria-hidden className="size-7 shrink-0" />
              </Line>
              <Hints material={m} />
            </div>
          ))}
      </div>
    </li>
  );
}
