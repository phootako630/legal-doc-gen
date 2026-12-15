// 审核工作区布局容器（#257，功能开关打开时才用）：按网页可用宽度分三档摆放字段表与右侧侧栏。
// ≥1280 两栏并排，中间分隔条可拖动、宽度存浏览器本地；<1280 侧栏改为右侧抽屉，点字段时滑出。
// 抽屉不遮挡整页、不加遮罩：律师开着抽屉也能继续点左边的字段；抽屉收起时侧栏仍挂载，材料不重新下载。
// 窗口跨过 1280 时两种布局互换，侧栏会重新挂载（材料重新加载当前页），这种切换少见，不为它共用一棵树。
import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react';
import { PanelRightOpen, X } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { cn } from '@/lib/utils';
import { useLayoutTier, useStoredSidebarWidth } from '@/hooks/useReviewLayout';
import {
  MIN_SIDEBAR_WIDTH,
  MIN_TABLE_WIDTH,
  SPLITTER_WIDTH,
  clampSidebarWidth,
  defaultSidebarWidth,
} from '@/lib/review-layout';
import { PanelSplitter } from './PanelSplitter';

interface ReviewWorkspaceLayoutProps {
  /** 字段表（自带卡片外框） */
  table: ReactNode;
  /** 右侧侧栏（材料 / 校验报告 / 高亮列表） */
  sidebar: ReactNode;
  /** 抽屉档（<1280）下侧栏是否展开；点字段时由审核页打开 */
  drawerOpen: boolean;
  onDrawerOpenChange: (open: boolean) => void;
}

/** 两栏同高、一屏内各自滚动（与旧版审核页的字段表高度一致） */
const ROW_HEIGHT = 'h-[calc(100vh-var(--spacing-header)-9rem)] min-h-[520px]';

export function ReviewWorkspaceLayout(props: ReviewWorkspaceLayoutProps) {
  const tier = useLayoutTier();
  const { onDrawerOpenChange } = props;
  // 进入抽屉档时一律从收起开始：并排档点过字段，缩窄窗口后抽屉不自己弹出，只在点字段时滑出
  useEffect(() => {
    if (tier === 'drawer') onDrawerOpenChange(false);
  }, [tier, onDrawerOpenChange]);
  if (tier === 'drawer') return <DrawerLayout {...props} />;
  return <SideBySide table={props.table} sidebar={props.sidebar} tier={tier} />;
}

function SideBySide({
  table,
  sidebar,
  tier,
}: Pick<ReviewWorkspaceLayoutProps, 'table' | 'sidebar'> & { tier: 'wide' | 'compact' }) {
  const rowRef = useRef<HTMLDivElement>(null);
  const [rowWidth, setRowWidth] = useState(0);
  const stored = useStoredSidebarWidth();

  // 绘制前量出容器宽度，避免先按 0 宽收拢再跳回
  useLayoutEffect(() => {
    const el = rowRef.current;
    if (!el) return;
    setRowWidth(el.clientWidth);
    const observer = new ResizeObserver(() => setRowWidth(el.clientWidth));
    observer.observe(el);
    return () => observer.disconnect();
  }, []);

  const width = clampSidebarWidth(stored.width ?? defaultSidebarWidth(tier), rowWidth);
  const max = Math.max(MIN_SIDEBAR_WIDTH, rowWidth - MIN_TABLE_WIDTH - SPLITTER_WIDTH);

  return (
    <div ref={rowRef} className={cn('flex', ROW_HEIGHT)}>
      <div className="flex min-w-0 flex-1 flex-col">{table}</div>
      <PanelSplitter
        width={width}
        min={MIN_SIDEBAR_WIDTH}
        max={max}
        onResize={stored.setWidth}
        onCommit={stored.commit}
      />
      <div className="flex min-h-0 shrink-0 flex-col" style={{ width }}>
        {sidebar}
      </div>
    </div>
  );
}

function DrawerLayout({
  table,
  sidebar,
  drawerOpen,
  onDrawerOpenChange,
}: ReviewWorkspaceLayoutProps) {
  const closeRef = useRef<HTMLButtonElement>(null);
  // 用按钮打开时焦点移进抽屉：按钮随即消失，焦点留在页面上 Esc 就收不起抽屉；
  // 点字段打开时焦点留在字段表，方便继续核对下一个字段
  const openFromButton = () => {
    onDrawerOpenChange(true);
    requestAnimationFrame(() => closeRef.current?.focus());
  };
  return (
    <div className={cn('relative flex flex-col', ROW_HEIGHT)}>
      {table}
      {!drawerOpen && (
        // 竖排贴在右边缘、落在页面右边距里，不压住字段表的状态列
        <button
          type="button"
          onClick={openFromButton}
          aria-label="材料与校验"
          className="fixed right-0 top-1/2 z-30 flex -translate-y-1/2 flex-col items-center gap-1.5 rounded-l-md border border-r-0 border-border bg-background px-1 py-3 text-xs font-medium leading-tight shadow-md transition-colors hover:bg-muted"
        >
          <PanelRightOpen className="h-3.5 w-3.5" />
          {[...'材料与校验'].map((ch) => (
            <span key={ch}>{ch}</span>
          ))}
        </button>
      )}
      <div
        role="complementary"
        aria-label="材料与校验面板"
        aria-hidden={!drawerOpen}
        inert={!drawerOpen}
        onKeyDown={(e) => {
          if (e.key === 'Escape') onDrawerOpenChange(false);
        }}
        className={cn(
          'fixed bottom-0 right-0 top-header z-40 flex w-[min(560px,calc(100vw-3rem))] flex-col border-l border-border bg-background shadow-2xl transition-transform duration-200 ease-out',
          drawerOpen ? 'translate-x-0' : 'translate-x-full shadow-none',
        )}
      >
        <div className="flex items-center justify-between px-4 pt-3">
          <span className="text-sm font-medium">材料与校验</span>
          <Button
            ref={closeRef}
            variant="ghost"
            size="sm"
            onClick={() => onDrawerOpenChange(false)}
            aria-label="收起材料面板"
            className="gap-1"
          >
            <X className="h-4 w-4" />
            收起
          </Button>
        </div>
        <div className="flex min-h-0 flex-1 flex-col p-3 pt-2">{sidebar}</div>
      </div>
    </div>
  );
}
