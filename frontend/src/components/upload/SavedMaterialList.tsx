// 补充材料页里案件已有的材料：读取中先画几行骨架，没读到时在同一位置写明原因，占的高度相同，周围不移位
import { Notice } from '@/components/layout/Notice';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import type { Supplement } from '@/hooks/useSupplement';
import { cn } from '@/lib/utils';
import { MaterialList } from './MaterialRowParts';
import { SavedMaterialRow } from './SavedMaterialRow';

/** 一行的高度、分栏同 SavedMaterialRow，窄屏操作同样换到下一行（MaterialRowParts 的 Line） */
function SkeletonRow() {
  return (
    <div className="flex gap-2 px-3 py-2">
      <span className="flex h-lh shrink-0 items-center text-sm">
        <Skeleton className="size-4" />
      </span>
      <div className="flex min-w-0 flex-1 flex-wrap items-center justify-end gap-x-3 gap-y-2">
        <div className="min-w-0 flex-1 basis-40">
          <div className="flex h-lh items-center text-sm"><Skeleton className="h-3.5 w-2/5" /></div>
          <div className="flex h-lh items-center text-xs"><Skeleton className="h-3 w-16" /></div>
        </div>
        <div className="flex items-center gap-2">
          <Skeleton className="h-8 w-47" />
          <Skeleton className="size-7" />
        </div>
      </div>
    </div>
  );
}

function Unlisted({ supplement }: { supplement: Supplement }) {
  const { loadError, placeholderRows, retryLoad } = supplement;
  return (
    <li className="grid *:[grid-area:1/1]">
      <div
        role={loadError ? undefined : 'status'}
        aria-label={loadError ? undefined : '正在读取已有的材料'}
        className={cn(loadError && 'invisible')}
      >
        <div aria-hidden className="divide-y divide-border">
          {Array.from({ length: placeholderRows }, (_, i) => <SkeletonRow key={i} />)}
        </div>
      </div>
      {loadError && (
        <Notice
          tone="error"
          dense
          className="m-2 self-center"
          action={<Button variant="outline" size="sm" onClick={retryLoad}>重试</Button>}
        >
          {loadError}
        </Notice>
      )}
    </li>
  );
}

interface SavedMaterialListProps {
  supplement: Supplement;
  /** 「合同」不止一份，类型是合同的几行标黄 */
  checkContracts: boolean;
}

export function SavedMaterialList({ supplement, checkContracts }: SavedMaterialListProps) {
  const { saved, choose } = supplement;
  return (
    <MaterialList title="案件里已有的材料">
      {saved ? (
        saved.map((m) => (
          <SavedMaterialRow
            key={m.id}
            saved={m}
            checkContracts={checkContracts}
            onChoose={(choice) => choose(m.id, choice)}
          />
        ))
      ) : (
        <Unlisted supplement={supplement} />
      )}
    </MaterialList>
  );
}
