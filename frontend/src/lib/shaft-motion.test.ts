// 登录页井道画面运动规则的测试：主轿厢跟表单进度走，其余轿厢停在整层、起停连续
import { describe, expect, it } from 'vitest';
import { idleCabFloor, mainCabFloor } from './shaft-motion';

describe('主轿厢', () => {
  const empty = { hasUsername: false, hasPassword: false, submitting: false };

  it('填一项升一层，提交再升一层', () => {
    const start = mainCabFloor(empty);
    expect(mainCabFloor({ ...empty, hasUsername: true })).toBe(start + 1);
    expect(mainCabFloor({ ...empty, hasPassword: true })).toBe(start + 1);
    expect(mainCabFloor({ ...empty, hasUsername: true, hasPassword: true })).toBe(start + 2);
    const submitting = { hasUsername: true, hasPassword: true, submitting: true };
    expect(mainCabFloor(submitting)).toBe(start + 3);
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
