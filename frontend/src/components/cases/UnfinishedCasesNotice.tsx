// 上传页提醒：还有几个案件没生成起诉状，点开到「我的案件」；读取失败不打扰
import { useEffect, useState } from 'react';
import { FolderOpen } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { fetchCases } from '@/lib/api';
import { unfinishedCount } from '@/lib/case-list';

export function UnfinishedCasesNotice({ onOpen }: { onOpen: () => void }) {
  const [count, setCount] = useState(0);

  useEffect(() => {
    fetchCases()
      .then((cases) => setCount(unfinishedCount(cases)))
      .catch(() => setCount(0));
  }, []);

  if (count === 0) return null;
  return (
    <div className="mb-6 flex items-center gap-3 rounded-lg border border-primary/30 bg-primary/5 px-4 py-3">
      <FolderOpen className="h-5 w-5 shrink-0 text-primary" />
      <p className="flex-1 text-sm font-medium">您有 {count} 个案件还没生成起诉状</p>
      <Button size="sm" onClick={onOpen}>
        查看我的案件
      </Button>
    </div>
  );
}
