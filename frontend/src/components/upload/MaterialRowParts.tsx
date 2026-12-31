// 上传页、补充材料页文件表共用的几小块：列表外框、一行的名称与操作、材料情况、类型下拉框、要律师留意的
import type { ComponentProps, ReactNode } from 'react';
import { CircleHelp, ScanText, TriangleAlert } from 'lucide-react';
import { NativeSelect } from '@/components/layout/NativeSelect';
import { splitHint } from '@/lib/material-split';
import {
  DOC_TYPE_OPTIONS,
  docTypeLabel,
  handoverListNote,
  typeChanged,
  unrecognizedNote,
} from '@/lib/materials';
import { repeatHint } from '@/lib/supplement';
import type { DocType, ParsedFile } from '@/lib/types';
import { cn } from '@/lib/utils';

interface MaterialListProps extends ComponentProps<'ul'> {
  title: string;
  hint?: string;
  /** 叠在各行上面的内容：各行照样占着高度，周围不移位 */
  cover?: ReactNode;
}

export function MaterialList({ title, hint, cover, className, ...list }: MaterialListProps) {
  return (
    <div className="flex flex-col gap-2">
      {/* 上传前后都占一行，读完时表格不往下跳 */}
      <p className="text-sm font-medium">
        {title}
        {hint && <span className="ml-2 text-xs font-normal text-muted-foreground">{hint}</span>}
      </p>
      <div className="relative grid grid-cols-1 overflow-hidden rounded-lg border border-border *:[grid-area:1/1]">
        <ul className={cn('divide-y divide-border', className)} {...list} />
        {cover}
      </div>
    </div>
  );
}

interface LineProps {
  name: string;
  notes: ReactNode;
  /** 已去掉的：名称划掉、变灰 */
  muted?: boolean;
  children: ReactNode;
}

/** 名称和说明在左，操作在右；窄屏放不下时操作换到下一行 */
export function Line({ name, notes, muted, children }: LineProps) {
  return (
    <div className="flex flex-wrap items-center justify-end gap-x-3 gap-y-2">
      <div className="min-w-0 flex-1 basis-40">
        <p
          className={cn(
            'truncate text-sm font-medium',
            muted ? 'text-muted-foreground line-through' : 'text-foreground',
          )}
          title={name}
        >
          {name}
        </p>
        <p className="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-xs text-muted-foreground">
          {notes}
        </p>
      </div>
      <div className="flex max-w-full flex-wrap items-center justify-end gap-2">{children}</div>
    </div>
  );
}

/** 一份材料的情况：扫描件、移交清单（不用律师处理，写成普通说明）、没认出类型、律师改过类型 */
export function MaterialNotes({ material: m }: { material: ParsedFile }) {
  const unrecognized = unrecognizedNote(m);
  const handoverList = handoverListNote(m);
  return (
    <>
      {m.is_scanned && (
        <span className="inline-flex items-center gap-1">
          <ScanText className="h-3.5 w-3.5" />
          扫描件
        </span>
      )}
      {handoverList && <span>{handoverList}</span>}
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

export function TypeSelect({ material: m, onChange }: {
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

interface HintsProps {
  material: ParsedFile;
  /** 补充材料时案件里保留的材料；上传页没有 */
  kept?: ParsedFile[];
}

/** 要律师留意的：该拆分没拆、有没识别的页、可能和案件里的重复 */
export function Hints({ material: m, kept = [] }: HintsProps) {
  return [splitHint(m), m.unread_note, repeatHint(m, kept)].map(
    (text) =>
      text && (
        <p key={text} className="flex items-start gap-1.5 text-xs text-status-review">
          <TriangleAlert className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          <span className="min-w-0 break-words">{text}。</span>
        </p>
      ),
  );
}
