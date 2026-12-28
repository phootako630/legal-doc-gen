// 起诉登记表筛选口径的测试：月份、状态件数、搜索、律师。名称、编号均为虚构
import { describe, expect, it } from 'vitest';
import type { RegisterEntry } from './register';
import {
  ANYONE,
  applyFilters,
  countByMonth,
  coversDay,
  defaultFilters,
  emptyTitle,
  filtersToShow,
  isNarrowed,
  monthsBetween,
  NOT_ASSIGNED,
  NOT_CONFIRMED,
  oneMonth,
  periodLabel,
  periodPresets,
  personOptions,
  samePeriod,
  shiftMonth,
  singleMonth,
  type RegisterFilters,
} from './register-filter';

const TODAY = '2026-12-24';
const jia = { username: 'jia', name: '虚构甲律师', active: true };
const left = { username: 'yi', name: '虚构乙律师', active: false };

let n = 0;
const entry = (over: Partial<RegisterEntry>): RegisterEntry => ({
  id: `e${++n}`,
  defendant: '虚构置业',
  contract_no: 'AH9000001',
  received_on: '2026-12-01',
  note: '',
  status: 'not_started',
  assignee: null,
  acknowledged_at: null,
  awaiting_receipt: false,
  assignments: [],
  lawyer: null,
  project_site: null,
  started_at: null,
  generated_at: null,
  overdue: false,
  linked: false,
  candidates: [],
  updated_at: 0,
  updated_by: null,
  version: 1,
  ...over,
});

describe('月份', () => {
  it('前后翻月跨年', () => {
    expect(shiftMonth('2026-01', -1)).toBe('2025-12');
    expect(shiftMonth('2026-12', 1)).toBe('2027-01');
    expect(shiftMonth('2026-12', -2)).toBe('2026-10');
  });

  it('先点哪个月都一样，点同一个月是单月', () => {
    expect(monthsBetween('2026-12', '2026-10')).toEqual(monthsBetween('2026-10', '2026-12'));
    expect(singleMonth(monthsBetween('2026-10', '2026-10'))).toBe('2026-10');
    expect(singleMonth(monthsBetween('2026-10', '2026-12'))).toBeNull();
    expect(singleMonth({ kind: 'all' })).toBeNull();
  });

  it('标题写法', () => {
    expect(periodLabel(oneMonth('2026-02'))).toBe('2026年2月');
    expect(periodLabel(monthsBetween('2026-10', '2026-12'))).toBe('2026年10–12月');
    expect(periodLabel(monthsBetween('2025-11', '2026-01'))).toBe('2025年11月–2026年1月');
    expect(periodLabel({ kind: 'all' })).toBe('全部月份');
  });

  it('快捷选项在年初也对', () => {
    const labels = periodPresets('2026-01').map((p) => `${p.label} ${periodLabel(p.period)}`);
    expect(labels).toEqual([
      '本月 2026年1月',
      '上月 2025年12月',
      '近 3 个月 2025年11月–2026年1月',
      '今年 2026年1月',
      '全部月份 全部月份',
    ]);
  });

  it('是不是同一个范围', () => {
    expect(samePeriod(oneMonth('2026-12'), oneMonth('2026-12'))).toBe(true);
    expect(samePeriod(oneMonth('2026-12'), oneMonth('2026-11'))).toBe(false);
    expect(samePeriod({ kind: 'all' }, { kind: 'earlier' })).toBe(false);
  });

  it('某天在不在所选月份里：月初月末都算', () => {
    const period = monthsBetween('2026-11', '2026-12');
    const days = ['2026-10-31', '2026-11-01', '2026-12-31', '2027-01-01'];
    expect(days.map((d) => coversDay(period, d))).toEqual([false, true, true, false]);
    expect(coversDay({ kind: 'all' }, '2020-01-01')).toBe(true);
  });

  it('每个月收到几件', () => {
    const counts = countByMonth([
      entry({}),
      entry({ received_on: '2026-12-31' }),
      entry({ received_on: '2025-12-31' }),
    ]);
    expect([...counts]).toEqual([['2026-12', 2], ['2025-12', 1]]);
  });
});

describe('筛选', () => {
  const entries = [
    entry({ id: 'a', assignee: jia }),
    entry({ id: 'b', status: 'check', lawyer: '虚构甲律师', note: '催过一次' }),
    entry({ id: 'c', status: 'external', contract_no: 'AH9000002' }),
    entry({ id: 'd', status: 'generated', lawyer: '虚构丙律师', project_site: '虚构花园' }),
    entry({ id: 'old', received_on: '2026-11-30', status: 'expired' }),
    entry({ id: 'left', received_on: '2026-11-30', assignee: left }),
    entry({ id: 'left-done', received_on: '2026-11-30', status: 'ignored', assignee: left }),
  ];
  const ids = (change: Partial<RegisterFilters>) =>
    applyFilters(entries, { ...defaultFilters(TODAY), ...change }, TODAY).shown.map((e) => e.id);

  it('默认只看本月', () => {
    expect(ids({})).toEqual(['a', 'b', 'c', 'd']);
    expect(isNarrowed(defaultFilters(TODAY))).toBe(false);
    expect(ids({ period: { kind: 'all' } })).toHaveLength(entries.length);
  });

  it('一条都没有时，分清是被筛掉了还是没有登记', () => {
    const title = (change: Partial<RegisterFilters>) =>
      emptyTitle({ ...defaultFilters(TODAY), ...change });
    expect(title({})).toBe('2026年12月没有登记');
    expect(title({ tab: 'check' })).toBe('没有符合条件的登记');
    expect(title({ query: ' ' })).toBe('2026年12月没有登记');
    expect(title({ period: { kind: 'all' } })).toBe('还没有登记');
    expect(title({ period: { kind: 'reassign' } })).toBe('没有要改派的登记了');
  });

  it('提醒里的两种：以前月份没完成的、要改派的', () => {
    expect(ids({ period: { kind: 'earlier' } })).toEqual(['old', 'left']);
    expect(ids({ period: { kind: 'reassign' } })).toEqual(['left']);
  });

  it('已生成、未用系统，已完成、不用处理合成「已完成」', () => {
    expect(ids({ tab: 'done' })).toEqual(['c', 'd']);
    expect(ids({ tab: 'check' })).toEqual(['b']);
  });

  it('搜索被告、编号、项目、备注，不跨着两项命中', () => {
    expect(ids({ query: 'ah 9000002' })).toEqual(['c']);
    expect(ids({ query: '催过' })).toEqual(['b']);
    expect(ids({ query: '花园' })).toEqual(['d']);
    expect(ids({ query: '置业AH' })).toEqual([]);
  });

  it('选律师：指派给他的、他经办的都算', () => {
    expect(ids({ person: '虚构甲律师' })).toEqual(['a', 'b']);
    expect(ids({ person: NOT_ASSIGNED })).toEqual(['b', 'c', 'd']);
  });

  it('只看指派律师还没确认收到的', () => {
    const [a, ...others] = entries;
    const waiting = [{ ...a, awaiting_receipt: true }, ...others];
    const filters = { ...defaultFilters(TODAY), person: NOT_CONFIRMED };
    expect(applyFilters(waiting, filters, TODAY).shown.map((e) => e.id)).toEqual(['a']);
    expect(applyFilters(entries, filters, TODAY).shown).toEqual([]);
    expect(personOptions([], NOT_CONFIRMED).map((o) => o.value)).toEqual([
      ANYONE,
      NOT_ASSIGNED,
      NOT_CONFIRMED,
    ]);
  });

  it('要看某一条：看得到的不动筛选，看不到的换到它那个月、清掉其他条件', () => {
    const here = entry({ received_on: '2026-12-02' });
    const earlier = entry({ received_on: '2026-10-15' });
    const all = [here, earlier];
    const searched = { ...defaultFilters(TODAY), query: here.defendant };
    expect(filtersToShow(here, all, searched, TODAY)).toBe(searched);
    const october = { ...defaultFilters(TODAY), period: oneMonth('2026-10') };
    expect(filtersToShow(earlier, all, searched, TODAY)).toEqual(october);
    // 月份对，但被别的条件筛掉了
    const done = { ...defaultFilters(TODAY), tab: 'done' as const };
    expect(filtersToShow(here, all, done, TODAY)).toEqual(defaultFilters(TODAY));
    // 从提醒点进来的「以前月份没完成的」里看得到，也不动
    const reminder = { ...defaultFilters(TODAY), period: { kind: 'earlier' as const } };
    expect(filtersToShow(earlier, all, reminder, TODAY)).toBe(reminder);
  });

  it('各状态件数随月份、搜索、律师变，不随正选着的状态变', () => {
    const counts = (change: Partial<RegisterFilters>) =>
      applyFilters(entries, { ...defaultFilters(TODAY), ...change }, TODAY).tabs.map((t) => t.count);
    expect(counts({})).toEqual([4, 1, 1, 0, 0, 2]);
    expect(counts({ tab: 'check' })).toEqual([4, 1, 1, 0, 0, 2]);
    expect(counts({ person: '虚构甲律师' })).toEqual([2, 1, 1, 0, 0, 0]);
  });

  it('同名的带着账号名：同一账号只列一项，选他时指派的、经办的都在', () => {
    const name = '虚构戊（a）';
    const same = [
      entry({ id: 'given', assignee: { username: 'a', name, active: true } }),
      entry({ id: 'done', status: 'generated', lawyer: name }),
      entry({ id: 'other', status: 'generated', lawyer: '虚构戊（b）' }),
    ];
    const options = personOptions(same, ANYONE).map((o) => o.value);
    expect(options.filter((v) => v.startsWith('虚构戊'))).toEqual([name, '虚构戊（b）']);
    const { shown } = applyFilters(same, { ...defaultFilters(TODAY), person: name }, TODAY);
    expect(shown.map((e) => e.id)).toEqual(['given', 'done']);
  });

  it('律师选项：每个名字一项，已停用的标明；正选着的人不在表里了也留着', () => {
    expect(personOptions(entries, ANYONE)).toEqual([
      { value: ANYONE, label: '所有律师' },
      { value: '虚构丙律师', label: '虚构丙律师' },
      { value: '虚构甲律师', label: '虚构甲律师' },
      { value: '虚构乙律师', label: '虚构乙律师（已停用）' },
      { value: NOT_ASSIGNED, label: '（没指派）' },
      { value: NOT_CONFIRMED, label: '（没确认）' },
    ]);
    expect(personOptions([], '虚构丁律师').map((o) => o.value)).toContain('虚构丁律师');
  });
});
