// 登录前页面井道画面运动规则的测试：主轿厢跟表单进度走，其余轿厢停在整层、起停连续
import { describe, expect, it } from 'vitest';
import { EMPTY_FORM, countFilled, idleCabFloor, mainCabFloor } from './shaft-motion';

describe('主轿厢', () => {
  const floor = (first: string, second: string, submitting = false) =>
    mainCabFloor({ filled: countFilled(first, second), submitting });

  it('填一项升一层，提交再升一层', () => {
    const start = mainCabFloor(EMPTY_FORM);
    expect(floor('', '')).toBe(start);
    expect(floor('a', '')).toBe(start + 1);
    expect(floor('', 'b')).toBe(start + 1);
    expect(floor('a', 'b')).toBe(start + 2);
    expect(floor('a', 'b', true)).toBe(start + 3);
  });
});

describe('其余轿厢', () => {
  it('每一站末尾停在整层上', () => {
    for (const second of [4, 4.9, 9, 14]) expect(idleCabFloor(0, second) % 1).toBe(0);
  });

  it('换站时不跳动', () => {
    for (let index = 0; index < 5; index++) {
      for (let t = 0; t < 40; t += 0.05) {
        expect(Math.abs(idleCabFloor(index, t + 0.05) - idleCabFloor(index, t))).toBeLessThan(0.15);
      }
    }
  });
});
