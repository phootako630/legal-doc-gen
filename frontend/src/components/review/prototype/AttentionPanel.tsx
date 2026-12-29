// 【原型，勿合并】方案 A：「需处理」清单，由代码按字段当前状态生成，律师改一项少一项；点字段名跳到左侧那一行
import { useState, type ReactNode } from 'react';
import { ChevronDown } from 'lucide-react';
import { cn } from '@/lib/utils';
import type { ReviewField } from '@/lib/types';
import type { AttentionGroups, ReasonItem } from '@/lib/prototype-attention-groups';

const PREVIEW = 6;
const LINK =
  'rounded-sm text-left font-medium text-foreground underline decoration-border underline-offset-4 outline-none ' +
  'hover:text-primary hover:decoration-primary focus-visible:ring-3 focus-visible:ring-ring/50';

type Select = (key: string) => void;

function FieldLinks({ rows, onSelect }: { rows: ReviewField[]; onSelect: Select }) {
  return rows.map((r, i) => (
    <span key={r.key}>
      {i > 0 && '、'}
      <button type="button" className={LINK} onClick={() => onSelect(r.key)}>{r.label}</button>
    </span>
  ));
}

function Group({ title, count, dot, children }: { title: string; count: number; dot: string; children: ReactNode }) {
  return (
    <section className="flex flex-col gap-2">
      <h3 className="flex items-center gap-2 text-sm font-semibold">
        <span className={cn('size-2 rounded-full', dot)} />
        {title}
        <span className="font-normal text-muted-foreground">{count} 项</span>
      </h3>
      <div className="flex flex-col gap-3 pl-4">{children}</div>
    </section>
  );
}

function Items({ items, showValue, onSelect }: { items: ReasonItem[]; showValue?: boolean; onSelect: Select }) {
  return items.map((item) => (
    <div key={item.rows[0].key} className="text-sm">
      <p>
        <FieldLinks rows={item.rows} onSelect={onSelect} />
        {showValue && item.rows.length === 1 && <span>：{item.rows[0].editedValue ?? item.rows[0].value}</span>}
      </p>
      {item.reason && <p className="line-clamp-2 text-xs text-muted-foreground" title={item.reason}>{item.reason}</p>}
    </div>
  ));
}

function Folded({ title, lines }: { title: string; lines: string[] }) {
  if (lines.length === 0) return null;
  return (
    <details className="group text-sm">
      <summary className="flex cursor-pointer list-none items-center gap-1 rounded-sm text-muted-foreground outline-none hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/50">
        <ChevronDown className="size-3.5 -rotate-90 group-open:rotate-0" />
        {title}
      </summary>
      <ul className="flex flex-col gap-1.5 pl-4 pt-2 text-foreground/80">
        {lines.map((l) => <li key={l}>{l}</li>)}
      </ul>
    </details>
  );
}

const countRows = (items: ReasonItem[]) => items.reduce((n, i) => n + i.rows.length, 0);

export function AttentionPanel({ groups, onSelect }: { groups: AttentionGroups; onSelect: Select }) {
  const [all, setAll] = useState(false);
  const { unclear, conflicts, missing, verify } = groups;
  const unclearRows = unclear ? (all ? unclear.rows : unclear.rows.slice(0, PREVIEW)) : [];
  return (
    <div className="flex flex-col gap-6">
      {unclear && (
        <section className="flex flex-col gap-2 rounded-lg bg-status-missing-bg px-4 py-3 text-sm">
          <h3 className="text-base font-semibold">先确认哪一份是本案合同</h3>
          <div>
            <p>材料里有 {unclear.contracts.length} 份合同，{unclear.why}：</p>
            {unclear.contracts.map((c) => <p key={c}>{c}</p>)}
          </div>
          <p>
            <span className="font-semibold text-status-missing">{unclear.rows.length} 项</span>因此没有填好：
            <FieldLinks rows={unclearRows} onSelect={onSelect} />
            {unclear.rows.length > PREVIEW && (
              <button
                type="button"
                className="ml-2 rounded-sm text-primary outline-none hover:underline focus-visible:ring-3 focus-visible:ring-ring/50"
                onClick={() => setAll(!all)}
              >
                {all ? '收起' : `显示全部 ${unclear.rows.length} 项`}
              </button>
            )}
          </p>
        </section>
      )}
      {(conflicts.items.length > 0 || conflicts.messages.length > 0) && (
        <Group title="对不上" count={countRows(conflicts.items)} dot="bg-status-conflict">
          {conflicts.messages.map((m) => <p key={m} className="text-sm">{m}</p>)}
          <Items items={conflicts.items} showValue onSelect={onSelect} />
        </Group>
      )}
      {missing.length > 0 && (
        <Group title="需要补充" count={countRows(missing)} dot="bg-status-missing">
          <Items items={missing} onSelect={onSelect} />
        </Group>
      )}
      {(verify.items.length > 0 || verify.messages.length > 0) && (
        <Group title="需要核实" count={countRows(verify.items)} dot="bg-status-review">
          {verify.messages.map((m) => <p key={m} className="text-sm">{m}</p>)}
          <Items items={verify.items} showValue onSelect={onSelect} />
        </Group>
      )}
      {groups.total === 0 && <p className="text-sm text-muted-foreground">没有需处理的</p>}
      <div className="flex flex-col gap-2 border-t border-border pt-4">
        <Folded title={`系统核对无误 ${groups.passed.length} 项`} lines={groups.passed} />
        <Folded title={`信息不全，没有核对 ${groups.skipped.length} 项`} lines={groups.skipped} />
      </div>
    </div>
  );
}
