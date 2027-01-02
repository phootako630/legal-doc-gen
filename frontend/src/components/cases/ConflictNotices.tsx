// 载入最新内容后的说明：修改没存上、断点选择没生效（列出内容），或上一次回答还在处理、没处理成功；进度页也显示
import type { ConflictNotice } from '@/lib/conflict-notice';
import { LostList } from './LostList';
import { Notice, NoticeLink } from '@/components/layout/Notice';

const TEXT: Record<ConflictNotice['kind'], string> = {
  edits: '这个案件在别处改过，已载入最新内容。',
  answered: '这个问题已经回答过，已载入最新内容。您这次的选择没有生效，需要的话请直接在表格里修改：',
  waiting:
    '这个问题已有一次回答正在处理（可能在别处提交，也可能是您刚才提交的），请稍候。处理完后，如果用的不是您这次的选择，会在这里说明。',
  retry: '上一次回答没有处理成功，请重新选择。',
  supplement:
    '这个案件已经在重新分析（可能在别处提交，也可能是您刚才提交的），这次选的材料没有再提交。分析完后请核对材料是否齐全，缺了的再点「补充材料」。',
  rechoose:
    '这个案件在别处改过或正在重新分析（也可能是您刚才提交的），这次改选没有提交。请看最新内容里的本案合同对不对，不对再点「改选」。',
};

interface ConflictNoticesProps {
  notices: ConflictNotice[];
  onDismiss: (notice: ConflictNotice) => void;
}

export function ConflictNotices({ notices, onDismiss }: ConflictNoticesProps) {
  return (
    <div className="flex flex-col gap-3 empty:hidden">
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
            {hasLost && <LostList notice={n} />}
            {/* 还没有结果：不能关掉，否则结果出来时就没有说明了 */}
            {n.kind !== 'waiting' && (
              <NoticeLink onClick={() => onDismiss(n)} className="mt-1">知道了</NoticeLink>
            )}
          </Notice>
        );
      })}
    </div>
  );
}
