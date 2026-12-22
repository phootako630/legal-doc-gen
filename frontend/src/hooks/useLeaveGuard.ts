// 页面内离开当前内容（切换页面、打开别的案件、退出登录）前的确认：先等修改存上，会丢东西时弹窗让律师决定
import { useCallback, useState } from 'react';
import type { LeaveRisk } from '@/hooks/useComplaintFlow';

/** 离开会丢什么；upload 是选好的材料还没开始分析 */
export type LeaveLoss = { reason: 'upload' } | LeaveRisk;

export interface LeavePrompt {
  loss: LeaveLoss;
  answer: (leave: boolean) => void;
}

export function useLeaveGuard() {
  const [prompt, setPrompt] = useState<LeavePrompt | null>(null);

  /** 弹窗询问，返回律师是否仍要离开 */
  const ask = useCallback(
    (loss: LeaveLoss) =>
      new Promise<boolean>((resolve) => {
        const answer = (leave: boolean) => {
          setPrompt(null);
          resolve(leave);
        };
        setPrompt({ loss, answer });
      }),
    [],
  );
  return { prompt, ask };
}
