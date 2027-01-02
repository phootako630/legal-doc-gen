// 「需处理」清单里的「重新分析后有变化」（#598）：补充材料、改选本案合同（#640）后都用它，每条写前后的值，点名称跳到那一栏（字段表里没有的只写名称）；改用新值在字段表那一栏点
import { useState } from 'react';
import type { ShownChange } from '@/lib/supplement-changes';
import { FieldLink, GroupTitle, PREVIEW, ShowAll, type Select } from './AttentionParts';

/** 条款原文很长：各留两行，悬停看全文 */
function Value({ label, text }: { label: string; text: string }) {
  return (
    <p className="line-clamp-2 break-words" title={text}>
      <span className="text-muted-foreground">{label}：</span>
      {text}
    </p>
  );
}

interface SupplementChangesProps {
  changes: ShownChange[];
  onSelect: Select;
}

export function SupplementChanges({ changes, onSelect }: SupplementChangesProps) {
  const [all, setAll] = useState(false);
  if (changes.length === 0) return null;
  const listed = all ? changes : changes.slice(0, PREVIEW);
  return (
    <section className="flex flex-col gap-2">
      <GroupTitle dot="bg-muted-foreground/50">
        重新分析后有变化
        <span className="font-normal text-muted-foreground">{changes.length} 项</span>
      </GroupTitle>
      <ul className="flex flex-col gap-3 pl-4 text-sm">
        {listed.map((c) => (
          <li key={c.key}>
            {c.hasRow ? (
              <FieldLink label={c.label} onClick={() => onSelect(c.key)} />
            ) : (
              <p className="font-medium">{c.label}</p>
            )}
            <Value label="重新分析前" text={c.before} />
            <Value label="重新分析后" text={c.after} />
            {c.lawyer !== null && <Value label="仍按您改的" text={c.lawyer.trim() || '（空）'} />}
          </li>
        ))}
      </ul>
      {changes.length > PREVIEW && (
        <p className="pl-4">
          <ShowAll all={all} count={changes.length} onToggle={() => setAll(!all)} />
        </p>
      )}
    </section>
  );
}
