// 上传页、补充材料页文件表共用的几小块：列表外框、一行的名称与操作、材料情况、类型下拉框、要律师留意的
import type { ReactNode } from 'react';
import { CircleHelp, ScanText, TriangleAlert } from 'lucide-react';
import { NativeSelect } from '@/components/layout/NativeSelect';
import { splitHint } from '@/lib/material-split';
import { DOC_TYPE_OPTIONS, docTypeLabel, typeChanged, unrecognizedNote } from '@/lib/materials';
import type { DocType, ParsedFile } from '@/lib/types';
import { cn } from '@/lib/utils';

interface MaterialListProps {
  title: string;
  hint?: string;
  children: ReactNode;
}

export function MaterialList({ title, hint, children }: MaterialListProps) {
  return (
    <div className="flex flex-col gap-2">
      {/* 上传前后都占一行，读完时表格不往下跳 */}
      <p className="text-sm font-medium">
        {title}
        {hint && <span className="ml-2 text-xs font-normal text-muted-foreground">{hint}</span>}
      </p>
      <ul className="divide-y divide-border overflow-hidden rounded-lg border border-border">
        {children}
      </ul>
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

/** 一份材料的情况：扫描件、没认出类型、律师改过类型 */
export function MaterialNotes({ material: m }: { material: ParsedFile }) {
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

/** 要律师留意的：该拆分没拆、有没识别的页 */
export function Hints({ material: m }: { material: ParsedFile }) {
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
