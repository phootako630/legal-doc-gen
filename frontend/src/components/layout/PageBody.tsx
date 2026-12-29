// 内容区：页边距、内容宽度、各块之间的间距都在这里，各块自己不带外边距
import type { ReactNode } from 'react';
import { cn } from '@/lib/utils';

/** 普通页面同宽；放宽、收窄、铺满的理由见 CODING_STANDARDS.md「同类页面同宽」 */
const WIDTH = {
  normal: 'max-w-6xl',
  narrow: 'max-w-4xl',
  wide: 'max-w-[1600px]',
  full: '',
} as const;

export type PageWidth = keyof typeof WIDTH;

interface PageBodyProps {
  width?: PageWidth;
  /** 审核工作区：一屏要放下字段表、材料和操作栏，块间距小一档 */
  dense?: boolean;
  children: ReactNode;
}

export function PageBody({ width = 'normal', dense, children }: PageBodyProps) {
  return (
    // 左右边距与顶栏（AppTopBar）一致，标题和内容左边缘对齐
    <main
      className={cn(
        'flex w-full flex-col px-3 py-6 sm:px-6',
        dense ? 'gap-4' : 'gap-6',
        WIDTH[width],
      )}
    >
      {children}
    </main>
  );
}
