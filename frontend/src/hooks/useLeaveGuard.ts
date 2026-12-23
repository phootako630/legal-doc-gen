// 离开当前内容会丢东西时弹窗，让律师决定留下还是离开。只管询问：等修改存上、判断会丢什么在 useComplaintFlow 的 settle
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
