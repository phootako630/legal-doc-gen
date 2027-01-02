// 生成起诉状（#359）：内容只取自已保存的那一份，和提交的版本号一致；不从页面取，律师可能已切到别的页面。
// 生成要等几秒，期间律师接着改、自动保存会让版本变新，请求因此被拒：这是自己改的，用新内容重来，不算别处改过。
import { CaseChangedError } from './api';
import type { AutoSave, Edits } from './auto-save';
import type { CaseState } from './types';

/** 一直边生成边改时最多提交几次，免得没完没了 */
const MAX_ATTEMPTS = 3;

interface GenerateOptions<T> {
  saver: Pick<AutoSave, 'state' | 'flush'>;
  /** 案件还开着、内容没换过：离开了，或保存时发现别处改过而载入了最新内容，都为 false */
  isCurrent: () => boolean;
  /** 收下正在输入的内容（会同步交给 saver） */
  collectDraft: () => void;
  /** 用这些修改生成，返回生成好的起诉状；版本不是最新时抛 CaseChangedError */
  request: (saved: Edits, version: number) => Promise<T>;
}

/** done 已生成；changed 在别处改过，没有生成；left 案件已离开或已载入最新内容，不用再处理 */
export type GenerateOutcome<T> =
  | { type: 'done'; complaint: T; version: number }
  | { type: 'changed'; latest: CaseState }
  | { type: 'left' };

/** 用 version 这一版生成成功后的案件，与重新打开时后端给的一致：不再是重新分析之前生成的，改选之前改过的几栏算核对过 */
export const generatedCase = (caseState: CaseState, version: number): CaseState => ({
  ...caseState,
  status: 'generated',
  generated_version: version,
  generated_before_supplement: false,
  edits_before_choice: {},
});

/** 存完修改后生成；存不上、请求失败、一直在改时抛中文错误 */
export async function generateSaved<T>(options: GenerateOptions<T>): Promise<GenerateOutcome<T>> {
  const { saver, isCurrent, collectDraft, request } = options;
  let rejected: { version: number; latest: CaseState } | null = null;
  for (let attempt = 1; ; attempt++) {
    collectDraft();
    const stored = await saver.flush();
    if (!isCurrent()) return { type: 'left' };
    if (!stored) throw new Error('有修改还没存上，暂时没有生成，请稍后再试');
    const { version, saved } = saver.state();
    // 自己的修改都存上了，版本没变或仍比服务器旧：被拒不是自己改的缘故
    if (rejected && (version === rejected.version || version < rejected.latest.version)) {
      return { type: 'changed', latest: rejected.latest };
    }
    if (attempt > MAX_ATTEMPTS) {
      throw new Error('生成期间内容一直在修改，暂时没有生成。修改已保存，请改完后再点一次');
    }
    try {
      const complaint = await request(saved, version);
      return isCurrent() ? { type: 'done', complaint, version } : { type: 'left' };
    } catch (err) {
      if (!isCurrent()) return { type: 'left' };
      if (!(err instanceof CaseChangedError)) throw err;
      rejected = { version, latest: err.latest };
    }
  }
}
