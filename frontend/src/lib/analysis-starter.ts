// 点「开始分析」：没受理（已有两个在分析、系统更新、断网）时材料留在上传页，稍后直接再点。
// 同一组材料再点用同一个请求编号：上次其实送到了、只是响应丢了的，接回那个案件，不重复分析。
import { RequestKeySpentError, startAnalysis } from './api';
import { newRequestKey } from './request-key';
import type { ParsedFile } from './types';

/** 返回发起分析的函数：受理后给出案件编号，没受理抛中文原因 */
export function createAnalysisStarter(send = startAnalysis) {
  let last: { files: ParsedFile[]; internetAllowed: boolean; key: string } | null = null;
  return async (files: ParsedFile[], internetAllowed: boolean): Promise<string> => {
    // 改了材料类型、拆分、补传后是新的材料列表，联网开关也算在请求内容里：换新编号
    const same = last?.files === files && last.internetAllowed === internetAllowed;
    const request = last && same ? last : { files, internetAllowed, key: newRequestKey() };
    last = request;
    try {
      const runId = await send(files, internetAllowed, request.key);
      if (last === request) last = null;
      return runId;
    } catch (err) {
      if (err instanceof RequestKeySpentError && last === request) last = null;
      throw err;
    }
  };
}
