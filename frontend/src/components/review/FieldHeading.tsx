// 材料面板顶部的标题条（MaterialPanel 用）：当前字段的名称、状态小标、值和来源说明，下面放材料内容。
// 窗口矮、上面的说明又多时，材料页最矮留 200px（min-h-50），再放不下就由这里连标题条一起滚动。200px 能看到约 10 行
// 原文，又不影响 1366×650 的单页和 1440×900 的各种情形（都不出面板滚动条）。
// 这个最小高度要靠中间各层传上来：包着材料内容的 flex-1 都不能加 min-h-0，否则材料页会溢出到面板外；自己滚动的框
// （PageCanvas、WordText、MissingField 的列表）只按 200px 算高度，不把全部内容的高度传上来。
import { useLayoutEffect, useRef, type ReactNode, type RefObject } from 'react';
import { cn } from '@/lib/utils';
import type { FieldStatus } from '@/lib/types';
import { FieldStatusBadge } from './FieldStatusBadge';

interface HeadingProps {
  label: string;
  value: string | null;
  /** 字段名旁的状态小标（与左侧字段表这一行同款）；正常值、断点页的候选值为 null，不出标 */
  status: FieldStatus | null;
  /** 来源说明全文（与左侧「来源」一栏同一份）；没有时为 null，不显示这一行 */
  source: string | null;
}

export default function FieldHeading({ children, ...heading }: HeadingProps & { children: ReactNode }) {
  const scrollRef = useRef<HTMLDivElement>(null);
  return (
    // -mx-1 px-1：给贴边按钮的焦点环留位置，不被滚动容器裁掉
    <div
      ref={scrollRef}
      data-material-scroller // 找高亮时量它露出多少（MaterialPanel、WordText 的 revealMark）
      className="-mx-1 flex h-full flex-col gap-2 overflow-y-auto px-1"
    >
      <HeadingBar {...heading} scrollRef={scrollRef} />
      <div className="flex-1">{children}</div>
    </div>
  );
}

/**
 * 顶部标题条：注明正在看哪个字段和它的值，律师盯着 PDF 看时不用回左侧找是哪一行，也能直接拿值对照这一页；值待核实、
 * 冲突或缺失时字段名旁出与左侧同款的状态小标，提醒这个值还不能直接用。左侧竖条、描边、浅底与左侧字段表的选中行一致
 * （主题色），一眼看出两边是同一个字段。不用琥珀色，免得和 PDF 上的命中框混在一起。值长时最多两行，悬停看全文。
 * 来源说明不截断：为什么待核实、为什么留空、要律师决定什么都写在里面，左侧那一栏只放得下开头；太长时在框内滚动，
 * 不把材料页挤没（高度取 5 行半，露出半行，看得出下面还有）
 */
function HeadingBar({
  label,
  value,
  status,
  source,
  scrollRef,
}: HeadingProps & { scrollRef: RefObject<HTMLDivElement | null> }) {
  // 换字段时面板回到顶部，先看到标题条；同一个字段改值、翻页时不动律师滚到的位置。写在这里而不写在 FieldHeading：
  // 标题条排在材料内容前面，它的 effect 先执行，WordText 找高亮时面板已经回到顶部，量到的位置才对
  useLayoutEffect(() => {
    if (scrollRef.current) scrollRef.current.scrollTop = 0;
  }, [label, scrollRef]);
  return (
    <div
      data-testid="material-field-heading"
      className={cn(
        'shrink-0 rounded-md border border-primary/40 bg-primary/5 py-2 pl-4 pr-3',
        'shadow-[inset_3px_0_0_var(--color-primary)]',
      )}
    >
      <div className="flex min-w-0 items-center gap-2">
        <p className="min-w-0 truncate text-xs text-muted-foreground" title={label}>
          当前项 · <span className="text-sm font-semibold text-foreground">{label}</span>
        </p>
        {status && <FieldStatusBadge status={status} className="shrink-0" />}
      </div>
      <p
        className={cn(
          'mt-0.5 line-clamp-2 break-all text-sm leading-snug',
          value ? 'text-foreground' : 'text-status-missing/70',
        )}
        title={value ?? undefined}
      >
        {value ?? '【待补充】'}
      </p>
      {source && (
        <p
          key={label}
          role="group"
          aria-label="来源说明"
          tabIndex={0}
          className="mt-1 max-h-30 overflow-y-auto whitespace-pre-wrap text-xs leading-relaxed text-muted-foreground [overflow-wrap:anywhere] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/30"
        >
          来源：{source}
        </p>
      )}
    </div>
  );
}
