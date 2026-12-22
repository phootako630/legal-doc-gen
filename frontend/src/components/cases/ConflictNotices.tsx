// 载入最新内容后的说明：修改没存上、断点选择没生效（列出内容），或上一次回答还在处理、没处理成功；进度页也显示
import type { ConflictNotice } from '@/lib/conflict-notice';
import { fieldNameMap } from '@/lib/field-map';
import { Notice } from './Notice';

const TEXT: Record<ConflictNotice['kind'], string> = {
  edits: '这个案件在别处改过，已载入最新内容。',
  answered: '这个问题已经回答过，已载入最新内容。您这次的选择没有生效，需要的话请直接修改字段：',
  waiting:
    '这个问题已有一次回答正在处理（可能在别处提交，也可能是您刚才提交的），请稍候。处理完后，如果用的不是您这次的选择，会在这里说明。',
  retry: '上一次回答没有处理成功，请重新选择。',
};

function LostList({ kind, lost }: { kind: 'edits' | 'answered'; lost: Record<string, string> }) {
  const blank = kind === 'edits' ? '（清空）' : '（留空）';
  return (
    <ul className="mt-1 list-disc space-y-0.5 pl-5">
      {Object.entries(lost).map(([key, value]) => (
        <li key={key} className="break-words">
          {fieldNameMap[key] ?? '其他字段'}：{value.trim() || blank}
        </li>
      ))}
    </ul>
  );
}

interface ConflictNoticesProps {
  notices: ConflictNotice[];
  onDismiss: (notice: ConflictNotice) => void;
}

export function ConflictNotices({ notices, onDismiss }: ConflictNoticesProps) {
  return (
    <div className="mb-4 flex flex-col gap-3 empty:hidden">
      {notices.map((n) => {
        const hasLost = 'lost' in n && Object.keys(n.lost).length > 0;
        return (
          <Notice key={n.kind}>
            <div>
              {TEXT[n.kind]}
              {n.kind === 'edits' &&
                (hasLost
                  ? '您刚才的这些修改没有存上，需要的话请重新填写：'
                  : '请核对后再继续。')}
            </div>
            {hasLost && <LostList kind={n.kind} lost={n.lost} />}
            {/* 还没有结果：不能关掉，否则结果出来时就没有说明了 */}
            {n.kind !== 'waiting' && (
              <button
                type="button"
                onClick={() => onDismiss(n)}
                className="mt-1 font-medium underline underline-offset-2 hover:text-amber-950"
              >
                知道了
              </button>
            )}
          </Notice>
        );
      })}
    </div>
  );
}
