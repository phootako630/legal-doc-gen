// 失败后隔一会儿自动重试：页面打开时查登录状态用（部署重启的几秒里后端连不上，恢复后自己接上）

/** 查登录状态失败后，每次重试前等多久（毫秒）：共重试 4 次，等待合计 7.5 秒 */
export const AUTH_STATUS_RETRY_DELAYS = [500, 1000, 2000, 4000];

/**
 * 执行 task，失败就按 delays 逐次等待后再试；次数用完抛出最后一次的错误。
 * signal 取消后不再等待、不再重试（页面已离开）。
 */
export async function withRetries<T>(
  task: () => Promise<T>,
  delays: readonly number[],
  signal: AbortSignal,
): Promise<T> {
  for (let i = 0; ; i += 1) {
    try {
      return await task();
    } catch (err) {
      if (i >= delays.length || signal.aborted) throw err;
      await pause(delays[i], signal);
      if (signal.aborted) throw err;
    }
  }
}

function pause(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve) => {
    const timer = setTimeout(resolve, ms);
    signal.addEventListener(
      'abort',
      () => {
        clearTimeout(timer);
        resolve();
      },
      { once: true },
    );
  });
}
