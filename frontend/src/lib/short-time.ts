// 界面上的日期和时间怎么写：「12月23日 15:20」，不是今年的带上年份。一律北京时间
const beijing = (ms: number) => new Date(ms + 8 * 3600 * 1000).toISOString();

/** 秒级时间戳 → 「2026-12-23 15:20」 */
export function formatDateTime(seconds: number): string {
  return beijing(seconds * 1000).slice(0, 16).replace('T', ' ');
}

/** 北京时间的今天：2026-12-23 */
export const beijingToday = () => beijing(Date.now()).slice(0, 10);

/** 2026-12-23 → 「12月23日」，不是今年的「2025年12月23日」 */
export function shortDay(day: string, today: string = beijingToday()): string {
  const [y, m, d] = day.split('-').map(Number);
  return `${day.slice(0, 4) === today.slice(0, 4) ? '' : `${y}年`}${m}月${d}日`;
}

/** 秒级时间戳 → 「12月23日 15:20」，年份同上 */
export function shortTime(seconds: number, today: string = beijingToday()): string {
  const [day, time] = formatDateTime(seconds).split(' ');
  return `${shortDay(day, today)} ${time}`;
}

export const weekday = (day: string) => `周${'日一二三四五六'[new Date(day).getUTCDay()]}`;

/** 日历组件按浏览器本地时间的零点表示一天：2026-12-23 ⇄ Date。不能用 new Date(day)，那是 UTC 零点，西半球会变成前一天 */
export function toLocalDate(day: string): Date {
  const [y, m, d] = day.split('-').map(Number);
  return new Date(y, m - 1, d);
}

export function fromLocalDate(date: Date): string {
  const two = (n: number) => String(n).padStart(2, '0');
  return `${date.getFullYear()}-${two(date.getMonth() + 1)}-${two(date.getDate())}`;
}
