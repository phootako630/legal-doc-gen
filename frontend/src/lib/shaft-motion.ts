// 登录页井道画面的运动规则：主轿厢随登录表单的进度升降，其余轿厢按固定停靠表往返。纯计算，画面在 shaft-scene.ts

/** 登录表单的进度，决定主轿厢停在哪一层 */
export interface LoginProgress {
  hasUsername: boolean;
  hasPassword: boolean;
  submitting: boolean;
}

/** 主轿厢空表单时停的楼层：在画面中下部，往上还有两层半的余量不出画面 */
const START_FLOOR = 4;

/** 填一项升一层；登录提交后从填满的位置再升一层，登录失败密码被清空，自然落回 */
export function mainCabFloor({ hasUsername, hasPassword, submitting }: LoginProgress): number {
  return START_FLOOR + Number(hasUsername) + Number(hasPassword) + Number(submitting);
}

/** 其余轿厢依次停靠的楼层，循环往复；相邻井道错开，不会齐上齐下 */
const STOPS = [
  [7, 3, 8, 5],
  [3, 6, 4, 7],
  [6, 4, 7, 3],
] as const;
/** 每一站的总时长（秒）与其中运行所占的比例，剩下的时间停在楼层上 */
const LEG_SECONDS = 5;
const MOVING_SHARE = 0.7;

/** 第 index 部其余轿厢在 seconds 时所在的楼层（小数 = 两层之间），起停平滑 */
export function idleCabFloor(index: number, seconds: number): number {
  const stops = STOPS[index % STOPS.length];
  const legs = seconds / LEG_SECONDS + index * 0.37;
  const leg = Math.floor(legs);
  const from = stops[leg % stops.length];
  const to = stops[(leg + 1) % stops.length];
  const u = Math.min(1, (legs - leg) / MOVING_SHARE);
  return from + (to - from) * u * u * (3 - 2 * u);
}
