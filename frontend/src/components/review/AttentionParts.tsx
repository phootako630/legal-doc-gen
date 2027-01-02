// 「需处理」清单各组共用的几小块：分组标题、点了跳到字段表那一行的字段名、「显示全部」。改选后要核对的几栏也用它列
import { useState, type ReactNode } from 'react';
import { cn } from '@/lib/utils';

/** 一次先列这么多，其余点「显示全部」 */
export const PREVIEW = 6;

export type Select = (key: string) => void;

export function GroupTitle({ dot, children }: { dot: string; children: ReactNode }) {
  return (
    <h3 className="flex items-center gap-2 text-sm font-semibold">
      <span className={cn('size-2 rounded-full', dot)} />
      {children}
    </h3>
  );
}

export function FieldLink({ label, onClick }: { label: string; onClick: () => void }) {
  return (
    <button
      type="button"
      className={
        'rounded-sm text-left font-medium text-foreground underline decoration-border underline-offset-4 outline-none ' +
        'hover:text-primary hover:decoration-primary focus-visible:ring-3 focus-visible:ring-ring/50'
      }
      onClick={onClick}
    >
      {label}
    </button>
  );
}

interface ShowAllProps {
  all: boolean;
  count: number;
  onToggle: () => void;
}

export function ShowAll({ all, count, onToggle }: ShowAllProps) {
  return (
    <button
      type="button"
      className="rounded-sm text-left text-sm text-primary outline-none hover:underline focus-visible:ring-3 focus-visible:ring-ring/50"
      onClick={onToggle}
    >
      {all ? '收起' : `显示全部 ${count} 项`}
    </button>
  );
}

/** 一串字段名，点哪个跳到哪一行 */
export function FieldLinks({ rows, onSelect }: { rows: { key: string; label: string }[]; onSelect: Select }) {
  const [all, setAll] = useState(false);
  const listed = all ? rows : rows.slice(0, PREVIEW);
  return (
    <>
      {listed.map((r, i) => (
        <span key={r.key}>
          {i > 0 && '、'}
          <FieldLink label={r.label} onClick={() => onSelect(r.key)} />
        </span>
      ))}
      {rows.length > PREVIEW && (
        <span className="ml-2">
          <ShowAll all={all} count={rows.length} onToggle={() => setAll(!all)} />
        </span>
      )}
    </>
  );
}
