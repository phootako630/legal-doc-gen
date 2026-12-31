// 审核页「需处理」清单（#586）：还有哪些要处理、为什么（归组见 lib/attention-list）；点名称跳到字段表那一行
import { useState } from 'react';
import { ChevronDown } from 'lucide-react';
import { Notice } from '@/components/layout/Notice';
import { RECHECK_FAILED_NOTE } from '@/lib/live-validations';
import type { AttentionItem, AttentionList } from '@/lib/attention-list';
import type { ShownChange } from '@/lib/supplement-changes';
import type { ReviewField } from '@/lib/types';
import { FieldLink, GroupTitle, PREVIEW, ShowAll, type Select } from './AttentionParts';
import { SupplementChanges } from './SupplementChanges';

/** 清单里带的值最多这么长：条款原文整段列出来就看不到重点了，全文点名称看 */
const VALUE_MAX = 40;

function FieldLinks({ rows, onSelect }: { rows: ReviewField[]; onSelect: Select }) {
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

interface GroupProps {
  title: string;
  dot: string;
  items: AttentionItem[];
  onSelect: Select;
}

function Group({ title, dot, items, onSelect }: GroupProps) {
  if (items.length === 0) return null;
  // 一个字段可能牵涉两处对不上，只算一项
  const count = new Set(items.flatMap((i) => i.rows.map((r) => r.key))).size;
  return (
    <section className="flex flex-col gap-2">
      <GroupTitle dot={dot}>
        {title}
        {count > 0 && <span className="font-normal text-muted-foreground">{count} 项</span>}
      </GroupTitle>
      <ul className="flex flex-col gap-3 pl-4 text-sm">
        {items.map((item) => (
          <li key={item.reason}>
            <FieldLinks rows={item.rows} onSelect={onSelect} />
            <ItemValue rows={item.rows} />
            {item.reason && (
              <p className="line-clamp-3 text-xs text-muted-foreground" title={item.reason}>
                {item.reason}
              </p>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}

/** 只涉及一个字段时带上现在的值，不用转头去左边看 */
function ItemValue({ rows }: { rows: ReviewField[] }) {
  if (rows.length !== 1) return null;
  const value = rows[0].editedValue ?? rows[0].value;
  if (!value) return null;
  const shown = value.length > VALUE_MAX ? `${value.slice(0, VALUE_MAX)}…` : value;
  return <span className="break-words">：{shown}</span>;
}

function Unclear({ unclear, onSelect }: { unclear: NonNullable<AttentionList['unclear']>; onSelect: Select }) {
  const { contracts, reason, rows } = unclear;
  return (
    <Notice tone="error" dense role="note" icon={null}>
      <div className="flex flex-col gap-2">
        <h3 className="text-base font-semibold">先确认哪一份是本案合同</h3>
        <p>材料里有 {contracts.length} 份合同，{reason}：</p>
        <ul>
          {contracts.map((c) => <li key={c}>《{c}》</li>)}
        </ul>
        <p>
          <span className="font-semibold text-status-missing">{rows.length} 项</span>要按本案合同填写或核对：
          <FieldLinks rows={rows} onSelect={onSelect} />
        </p>
      </div>
    </Notice>
  );
}

function Folded({ title, lines }: { title: string; lines: string[] }) {
  if (lines.length === 0) return null;
  return (
    <details className="group text-sm">
      <summary className="flex cursor-pointer list-none items-center gap-1 rounded-sm text-muted-foreground outline-none hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/50">
        <ChevronDown className="size-3.5 -rotate-90 group-open:rotate-0" />
        {title} {lines.length} 项
      </summary>
      <ul className="flex flex-col gap-1.5 pl-4 pt-2 text-foreground/80">
        {lines.map((l) => <li key={l}>{l}</li>)}
      </ul>
    </details>
  );
}

interface AttentionPanelProps {
  list: AttentionList;
  /** 补充材料后系统给出的值变了的几栏（#598），不影响生成；没补充过为空 */
  changes?: ShownChange[];
  /** 最近一次重算失败：清单可能不是最新 */
  stale: boolean;
  onSelect: Select;
}

export function AttentionPanel({ list, changes = [], stale, onSelect }: AttentionPanelProps) {
  return (
    <div className="flex flex-col gap-6">
      {stale && (
        <Notice dense role="status" icon={null} className="text-xs">{RECHECK_FAILED_NOTE}</Notice>
      )}
      <SupplementChanges changes={changes} onSelect={onSelect} />
      {list.total === 0 && changes.length === 0 && <p className="text-sm text-muted-foreground">没有需处理的</p>}
      {list.unclear && <Unclear unclear={list.unclear} onSelect={onSelect} />}
      <Group title="对不上" dot="bg-status-conflict" items={list.conflicts} onSelect={onSelect} />
      <Group title="需要补充" dot="bg-status-missing" items={list.missing} onSelect={onSelect} />
      <Group title="需要核实" dot="bg-status-review" items={list.verify} onSelect={onSelect} />
      {list.reminders.length > 0 && (
        <section className="flex flex-col gap-2">
          <GroupTitle dot="bg-muted-foreground/50">请留意</GroupTitle>
          <ul className="flex flex-col gap-1.5 pl-4 text-sm">
            {list.reminders.map((m) => <li key={m}>{m}</li>)}
          </ul>
        </section>
      )}
      <div className="flex flex-col gap-2 empty:hidden">
        <Folded title="系统核对无误" lines={list.passed} />
        <Folded title="信息不全，没有核对" lines={list.skipped} />
      </div>
    </div>
  );
}
