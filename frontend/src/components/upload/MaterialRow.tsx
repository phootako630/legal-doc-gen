// 上传页、补充材料页（新增的文件）文件表的一行：文件名、大小、移除；读完后加上材料类型下拉框和拆分。拆分过的文件，拆出的各份列在它下面，
// 各选各的类型，重新拆分、撤销、移除对着整个文件
import { FileText, Scissors, X } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip';
import { canSplit, pageList, splitHint } from '@/lib/material-split';
import { typeUnrecognized } from '@/lib/materials';
import type { DocType, ParsedFile } from '@/lib/types';
import { formatFileSize } from '@/lib/upload-limits';
import { rowName, type UploadRow } from '@/lib/upload-rows';
import { cn } from '@/lib/utils';
import { Hints, Line, MaterialNotes, TypeSelect } from './MaterialRowParts';

interface MaterialRowProps {
  row: UploadRow;
  /** 已经传过一次：这时还没传的是后来新增的文件，要写明 */
  uploaded: boolean;
  /** 「合同」不止一份，类型是合同的几行标黄 */
  checkContracts: boolean;
  /** 补充材料时案件里保留的材料名：新增的与它同名，提醒律师核对 */
  savedNames?: string[];
  onRemove: (file: File) => void;
  onChangeType: (index: number, type: DocType) => void;
  onSplit: (material: ParsedFile) => void;
  onUndoSplit: (material: ParsedFile) => void;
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
  const { row, uploaded, checkContracts, savedNames } = props;
  const { onRemove, onChangeType, onSplit, onUndoSplit } = props;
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
              aria-label={`移除 ${name}`}
              onClick={() => onRemove(file)}
              className="text-muted-foreground hover:bg-destructive/10 hover:text-destructive"
            >
              <X />
            </Button>
          )}
        </Line>
        {whole && <Hints material={whole.material} savedNames={savedNames} />}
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
                {/* 与上面一行的移除按钮同宽，下拉框上下对齐 */}
                <span aria-hidden className="size-7 shrink-0" />
              </Line>
              <Hints material={m} savedNames={savedNames} />
            </div>
          ))}
      </div>
    </li>
  );
}
