// 一个案件的定稿：上传（可能传错案件时先问律师）、标记未修改、撤回；做完让页面重新读取案件列表
import { useState } from 'react';
import { alreadySubmitted, finalDraftFileError, uploadConfirmed } from '@/lib/final-draft';
import { markUnmodified, uploadFinalDraft, withdrawFinalDraft } from '@/lib/final-draft-api';
import { messageOf } from '@/lib/request';
import type { FinalDraft } from '@/lib/types';

export type FinalDraftAction = 'upload' | 'unmodified' | 'withdraw';

/** late：案件到期后补传，已经交过的不会换掉 */
export function useFinalDraft(runId: string, late: boolean, onChanged: () => void) {
  const [busy, setBusy] = useState<FinalDraftAction | null>(null);
  const [error, setError] = useState<string | null>(null);
  /** 刚做完的结果：重新读取列表要一两秒、也可能读不到，先用它显示 */
  const [saved, setSaved] = useState<FinalDraft | null>(null);
  /** 补传时发现已经交过了，后端给的说明 */
  const [taken, setTaken] = useState<string | null>(null);
  /** 等律师回答是不是本案的文件 */
  const [doubt, setDoubt] = useState<{ reason: string; answer: (yes: boolean) => void } | null>(null);

  const run = async (action: FinalDraftAction, work: () => Promise<FinalDraft | null>) => {
    setBusy(action);
    setError(null);
    try {
      const result = await work();
      if (!result) return; // 律师说不是本案的，没有保存
      setSaved(result);
      onChanged();
    } catch (err) {
      const reason = alreadySubmitted(err);
      if (!reason) return setError(messageOf(err));
      setTaken(reason);
      onChanged(); // 列表是旧的
    } finally {
      setBusy(null);
    }
  };
  const ask = (reason: string) =>
    new Promise<boolean>((resolve) => {
      const answer = (yes: boolean) => {
        setDoubt(null);
        resolve(yes);
      };
      setDoubt({ reason, answer });
    });

  return {
    busy,
    error,
    saved,
    taken,
    doubt,
    upload: (file: File) => {
      const problem = finalDraftFileError(file);
      if (problem) return setError(problem);
      const send = (confirmed: boolean) => uploadFinalDraft(runId, file, confirmed, late);
      void run('upload', () => uploadConfirmed(send, ask));
    },
    markUnmodified: () => void run('unmodified', () => markUnmodified(runId, late)),
    withdraw: () => void run('withdraw', () => withdrawFinalDraft(runId)),
  };
}
