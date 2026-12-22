// 案件顶部的提醒：修改没存上、已到期、最后一天、别处改过、生成后又改过
import { useEffect, useState, type ReactNode } from 'react';
import { TriangleAlert } from 'lucide-react';
import { Alert, AlertDescription } from '@/components/ui/alert';
import type { ConflictNotice } from '@/hooks/useComplaintFlow';
import type { SaveState } from '@/lib/auto-save';
import { purgeInfo } from '@/lib/case-list';
import { fieldNameMap } from '@/lib/field-map';
import type { CaseState } from '@/lib/types';
import { cn } from '@/lib/utils';

interface CaseNoticesProps {
  caseState: CaseState;
  save: SaveState | null;
  conflict: ConflictNotice | null;
  onDismissConflict: () => void;
}

const MINUTE_MS = 60_000;

/** 每分钟更新一次的当前时间：页面一直开着，进入最后一天时也会出现提醒 */
function useNow(): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), MINUTE_MS);
    return () => clearInterval(timer);
  }, []);
  return now;
}

function Notice({ urgent, children }: { urgent?: boolean; children: ReactNode }) {
  return (
    <Alert className={urgent ? 'border-red-300 bg-red-50' : 'border-amber-200 bg-amber-50'}>
      <TriangleAlert className={cn('h-4 w-4', urgent ? 'text-red-600' : 'text-amber-600')} />
      <AlertDescription className={urgent ? 'text-red-900' : 'text-amber-900'}>
        {children}
      </AlertDescription>
    </Alert>
  );
}

export function CaseNotices({ caseState, save, conflict, onDismissConflict }: CaseNoticesProps) {
  const purge = purgeInfo(caseState.expires_at, useNow());
  const expired = save?.phase === 'expired' || purge.expired;
  const generatedVersion = caseState.generated_version;
  const changedSinceGenerated =
    generatedVersion !== null &&
    save !== null &&
    (save.version > generatedVersion || save.phase === 'saving' || save.phase === 'retrying');

  return (
    <div className="mb-4 flex flex-col gap-3 empty:hidden">
      {expired && (
        <Notice urgent>
          这个案件已到期清除，之后的修改没有保存，也不能再生成起诉状。如仍需要，请重新上传材料。
        </Notice>
      )}
      {!expired && save?.phase === 'retrying' && (
        <Notice urgent>有修改没存上，系统正在自动重试。存上之前请不要关闭这个页面。</Notice>
      )}
      {!expired && purge.lastDay && (
        <Notice urgent>这个案件{purge.text}，请在此之前导出起诉状。</Notice>
      )}
      {conflict && <Conflict notice={conflict} onDismiss={onDismissConflict} />}
      {!expired && changedSinceGenerated && (
        <Notice>已生成起诉状，之后又改过。请重新生成，以免用到旧的内容。</Notice>
      )}
    </div>
  );
}

function Conflict({ notice, onDismiss }: { notice: ConflictNotice; onDismiss: () => void }) {
  const lost = notice.kind === 'edits' ? Object.entries(notice.lost) : [];
  return (
    <Notice>
      {notice.kind === 'answered' ? (
        <div>这个问题已经在别处回答过，已载入最新内容，本次选择没有提交。请核对相关字段，需要时直接修改。</div>
      ) : (
        <div>
          这个案件在别处改过，已载入最新内容。
          {lost.length > 0 ? '您刚才的这些修改没有存上，需要的话请重新填写：' : '请核对后再继续。'}
        </div>
      )}
      {lost.length > 0 && (
        <ul className="mt-1 list-disc space-y-0.5 pl-5">
          {lost.map(([key, value]) => (
            <li key={key} className="break-words">
              {fieldNameMap[key] ?? '其他字段'}：{value.trim() || '（清空）'}
            </li>
          ))}
        </ul>
      )}
      <button
        type="button"
        onClick={onDismiss}
        className="mt-1 font-medium underline underline-offset-2 hover:text-amber-950"
      >
        知道了
      </button>
    </Notice>
  );
}
