// 自动重试：中途恢复就返回结果；一直失败在约 10 秒内放弃；取消后不再请求
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { AUTH_STATUS_RETRY_DELAYS, withRetries } from './retry';

beforeEach(() => void vi.useFakeTimers());
afterEach(() => void vi.useRealTimers());

const failing = (times: number) => {
  let calls = 0;
  return vi.fn(async () => {
    calls += 1;
    if (calls <= times) throw new Error(`第 ${calls} 次失败`);
    return '好了';
  });
};

it('一次就成功时不等待、不重复请求', async () => {
  const task = failing(0);
  await expect(withRetries(task, [500], new AbortController().signal)).resolves.toBe('好了');
  expect(task).toHaveBeenCalledTimes(1);
});

it('按间隔重试，恢复后返回结果', async () => {
  const task = failing(2);
  const result = withRetries(task, [500, 1000, 2000], new AbortController().signal);
  await vi.advanceTimersByTimeAsync(499);
  expect(task).toHaveBeenCalledTimes(1);
  await vi.advanceTimersByTimeAsync(1);
  expect(task).toHaveBeenCalledTimes(2);
  await vi.advanceTimersByTimeAsync(1000);
  await expect(result).resolves.toBe('好了');
  expect(task).toHaveBeenCalledTimes(3);
});

it('一直失败：次数用完抛出最后一次的错误，等待间隔递增、合计不超过 10 秒', async () => {
  const delays = AUTH_STATUS_RETRY_DELAYS;
  expect([...delays].sort((a, b) => a - b)).toEqual(delays);
  const total = delays.reduce((a, b) => a + b, 0);
  expect(total).toBeLessThanOrEqual(10_000);

  const task = failing(99);
  const outcome = withRetries(task, delays, new AbortController().signal).catch((e: Error) => e);
  await vi.advanceTimersByTimeAsync(total);
  expect(await outcome).toEqual(new Error(`第 ${delays.length + 1} 次失败`));
  expect(task).toHaveBeenCalledTimes(delays.length + 1);
});

it('等待期间取消：立即结束，不再请求', async () => {
  const task = failing(99);
  const ctrl = new AbortController();
  const outcome = withRetries(task, [500, 1000], ctrl.signal).catch((e: Error) => e);
  await vi.advanceTimersByTimeAsync(100);
  ctrl.abort();
  expect(await outcome).toBeInstanceOf(Error);
  await vi.advanceTimersByTimeAsync(5000);
  expect(task).toHaveBeenCalledTimes(1);
  expect(vi.getTimerCount()).toBe(0);
});
