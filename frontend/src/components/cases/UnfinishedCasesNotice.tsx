// 上传页提醒：还有几个案件没生成起诉状，点开到「我的案件」；读取失败不打扰
import { useEffect } from 'react';
import { FolderOpen } from 'lucide-react';
import { Notice } from '@/components/layout/Notice';
import { Button } from '@/components/ui/button';
import { unfinishedCount } from '@/lib/case-list';
import type { CaseSummary } from '@/lib/types';

interface UnfinishedCasesNoticeProps {
  /** 还没取到为 null */
  cases: CaseSummary[] | null;
  reload: () => Promise<void>;
  onOpen: () => void;
}

export function UnfinishedCasesNotice({ cases, reload, onOpen }: UnfinishedCasesNoticeProps) {
  // 每次回到上传页都数一遍最新的；刚打开页面时由 useCaseWatch 取，这里不会重复取
  useEffect(() => {
    void reload();
  }, [reload]);

  const count = unfinishedCount(cases ?? []);
  if (count === 0) return null;
  return (
    <Notice
      tone="info"
      role="note"
      icon={<FolderOpen className="size-5" />}
      action={
        <Button size="sm" variant="outline" onClick={onOpen}>
          查看我的案件
        </Button>
      }
    >
      <p className="font-medium">您有 {count} 个案件还没生成起诉状</p>
    </Notice>
  );
}
