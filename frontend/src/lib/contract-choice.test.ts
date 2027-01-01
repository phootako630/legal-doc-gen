// 「本案是哪份合同」断点（#635）：选什么交什么，缺了的不让提交，同一份不会既是主合同又是订单
import { describe, expect, it } from 'vitest';
import { answerText, EMPTY_DRAFT, toAnswer, toggleRole, type ContractDraft } from './contract-choice';

const CONTRACTS = ['主合同.pdf', '订单1.pdf', '订单2.pdf'].map((filename) => ({
  filename,
  is_scanned: filename === '主合同.pdf',
  page_count: 1,
}));

const marked = (choice: ContractDraft['choice'], roles: ContractDraft['roles'] = {}) =>
  toAnswer({ choice, roles }, CONTRACTS);

describe('提交的选择', () => {
  it('一开始什么都没选，不能提交', () => {
    expect(toAnswer(EMPTY_DRAFT, CONTRACTS)).toEqual({ error: '请先选择本案的情形' });
  });

  it('只诉其中一份：要点选哪一份，之前标过的订单不带上', () => {
    expect(marked('single')).toHaveProperty('error');
    expect(marked('single', { '主合同.pdf': 'contract', '订单1.pdf': 'order' })).toEqual({
      answer: { choice: 'single', contract: '主合同.pdf' },
    });
  });

  it('一份主合同加几张订单：主合同、订单都要选', () => {
    expect(marked('main_orders', { '订单1.pdf': 'order' })).toEqual({ error: '请选择哪一份是主合同' });
    expect(marked('main_orders', { '主合同.pdf': 'contract' })).toHaveProperty('error');
    expect(
      marked('main_orders', { '订单2.pdf': 'order', '主合同.pdf': 'contract', '订单1.pdf': 'order' }),
    ).toEqual({
      answer: { choice: 'main_orders', contract: '主合同.pdf', orders: ['订单1.pdf', '订单2.pdf'] },
    });
  });

  it('合并起诉、不确定：不用再选', () => {
    expect(marked('merge')).toEqual({ answer: { choice: 'merge' } });
    expect(marked('unsure', { '主合同.pdf': 'contract' })).toEqual({ answer: { choice: 'unsure' } });
  });
});

describe('给合同标上是什么', () => {
  const roles = (...steps: [string, 'contract' | 'order'][]) =>
    steps.reduce<ContractDraft>((d, [name, role]) => toggleRole(d, name, role), EMPTY_DRAFT).roles;

  it('主合同只有一份，同一份改标的以后一次为准，再点一次取消', () => {
    expect(roles(['a', 'contract'], ['b', 'contract'])).toEqual({ b: 'contract' });
    expect(roles(['a', 'contract'], ['a', 'order'])).toEqual({ a: 'order' });
    expect(roles(['a', 'order'], ['b', 'order'], ['a', 'order'])).toEqual({ b: 'order' });
  });
});

it('写成文字，与后端同一种写法', () => {
  expect(answerText({ choice: 'unsure' })).toBe('不确定');
  expect(answerText({ choice: 'single', contract: 'a.pdf' })).toBe('只诉其中一份合同（《a.pdf》）');
  expect(answerText({ choice: 'main_orders', contract: 'a.pdf', orders: ['b.pdf', 'c.pdf'] })).toBe(
    '一份主合同加几张订单（主合同《a.pdf》，订单《b.pdf》、《c.pdf》）',
  );
});
