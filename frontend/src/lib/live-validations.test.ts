// 审核页改字段后重算校验（#216）：防抖调接口、更新面板与冲突标记、旧响应不覆盖新响应、失败保留原结论并提示、
// 没有修改不调接口；改过字段后「说明」与高亮列表上方加提示。数据全部虚构
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { HighlightList } from '@/components/review/HighlightList';
import { ValidationReport } from '@/components/review/ValidationReport';
import { recheckValidations } from './api';
import {
  applyEditMap,
  buildReviewFields,
  editedOriginals,
  withValidations,
} from './build-review-fields';
import {
  HIGHLIGHT_OUTDATED_NOTE,
  RECHECK_DELAY_MS,
  RECHECK_FAILED_NOTE,
  REPORT_OUTDATED_NOTE,
  liveValidationsView,
  mergeValidations,
  nextOutcome,
  scheduleRecheck,
  type RecheckOutcome,
} from './live-validations';
import type { EditedOriginals, ExtractedFields, ValidateResponse, ValidationCheck } from './types';

const FIELDS = {
  total_amount: { value: 900000, src: '《审批表》' },
  paid_amount: { value: 638667.2, src: '《审批表》' },
  unpaid_amount: { value: 256266.8, src: '《审批表》第1页（OCR识别，请核实）' },
  elevator_qty: { value: 6, src: '《审批表》签约台数' },
} as unknown as ExtractedFields;

function check(key: string, over: Partial<ValidationCheck> = {}): ValidationCheck {
  return {
    key,
    passed: true,
    applicable: true,
    is_conflict: false,
    needs_review: false,
    message: `${key} 通过`,
    related_fields: [],
    ...over,
  };
}

const AMOUNT_CONFLICT = check('amount_reconcile', {
  passed: false,
  is_conflict: true,
  message: '金额对不上',
  related_fields: ['total_amount', 'paid_amount', 'unpaid_amount'],
});
const AMOUNT_OK = check('amount_reconcile', {
  message: '金额对得上',
  related_fields: ['total_amount', 'paid_amount', 'unpaid_amount'],
});
const QTY_CONFLICT = check('qty_consistency', {
  passed: false,
  is_conflict: true,
  message: '台数不一致',
});
const QTY_CONFIRMED = check('qty_consistency', {
  needs_review: true,
  message: '台数不一致：审批表 6 台；合同 5 台。律师已确认按 5 台。',
});
const MATERIALS = check('materials', { needs_review: true, message: '缺验收报告' });
// 分析时的结论：金额冲突、台数冲突、材料提醒
const BASE = [AMOUNT_CONFLICT, QTY_CONFLICT, MATERIALS];

function statusOf(validations: ValidationCheck[], key: string, edits: Record<string, string> = {}) {
  const rows = buildReviewFields(FIELDS, BASE).map((r) =>
    key in edits ? { ...r, editedValue: edits[key] } : r,
  );
  return withValidations(rows, FIELDS, validations).find((r) => r.key === key)?.status;
}

/** 接口返回；旧后端只有结论，没有重新推出的字段 */
function fresh(...validations: ValidationCheck[]): ValidateResponse {
  return { validations };
}

/** 可手动结束的请求：模拟慢响应、乱序到达 */
function deferred() {
  let resolve!: (v: ValidateResponse) => void;
  let reject!: (e: Error) => void;
  const promise = new Promise<ValidateResponse>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

beforeEach(() => vi.useFakeTimers());
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe('改字段后重算', () => {
  it('停顿约 500ms 后调接口，提交的字段与生成起诉状时同一份', async () => {
    const recheck = vi.fn(async () => fresh(AMOUNT_OK));
    const onDone = vi.fn();
    const edits = { total_amount: '894934' };
    scheduleRecheck({ original: FIELDS, edits, recheck, onDone, onFail: vi.fn() });

    await vi.advanceTimersByTimeAsync(RECHECK_DELAY_MS - 1);
    expect(recheck).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(1);
    expect(recheck).toHaveBeenCalledTimes(1);

    const [sent, originals] = recheck.mock.calls[0] as unknown as [ExtractedFields, EditedOriginals];
    expect(sent).toEqual(applyEditMap(FIELDS, edits)); // 「生成起诉状」提交的也是它
    expect(sent.total_amount).toMatchObject({ value: '894934', src: '律师人工确认修改' });
    // 另带律师改过的字段原来的样子，没改的不带
    expect(originals).toEqual({ total_amount: FIELDS.total_amount });
    expect(onDone).toHaveBeenCalledWith(fresh(AMOUNT_OK));
  });

  it('原来的样子只带律师在审核页改过、会写回的字段：断点里定过没再改的、联系人都不带', () => {
    const fields = {
      ...FIELDS,
      elevator_qty: { value: 5, src: '律师确认' },
      contacts: [{ name: { value: '虚构联系人', src: '' }, phone: { value: null, src: '' } }],
    } as unknown as ExtractedFields;
    const edits = { paid_amount: '1', contacts: '虚构联系人（1）', no_such_field: 'x' };
    expect(editedOriginals(fields, edits)).toEqual({ paid_amount: FIELDS.paid_amount });
    applyEditMap(fields, edits); // 写回在副本上做，原来的样子不变
    expect(fields.paid_amount).toEqual({ value: 638667.2, src: '《审批表》' });
  });

  it('新结论更新面板与字段表冲突标记：金额改正后冲突消失，律师确认的台数照后端结论显示', () => {
    const edits = { total_amount: '894934' };
    const outcome = nextOutcome(null, BASE, fresh(AMOUNT_OK, QTY_CONFIRMED));
    const live = liveValidationsView(BASE, edits, outcome);
    expect(live).toEqual({
      validations: [AMOUNT_OK, QTY_CONFIRMED, MATERIALS],
      edited: true,
      stale: false,
      refreshed: {}, // 旧后端没有重新推出的字段
    });

    expect(statusOf(BASE, 'unpaid_amount')).toBe('conflict');
    // 冲突消失后按出处回到原状态：未付金额来自扫描件仍是待核实，已付金额正常
    expect(statusOf(live.validations, 'unpaid_amount')).toBe('ocr_uncertain');
    expect(statusOf(live.validations, 'paid_amount')).toBe('normal');
    expect(statusOf(live.validations, 'total_amount', edits)).toBe('normal');
    expect(statusOf(BASE, 'elevator_qty')).toBe('conflict');
    expect(statusOf(live.validations, 'elevator_qty')).toBe('normal');

    const html = renderToStaticMarkup(
      createElement(ValidationReport, {
        report: '模型写的说明',
        validations: live.validations,
        edited: true,
      }),
    );
    expect(html).toContain('金额对得上');
    expect(html).toContain('律师已确认按 5 台');
    expect(html).not.toContain('金额对不上');
    expect(html).toContain('模型写的说明'); // 说明不重写
    expect(html.indexOf(REPORT_OUTDATED_NOTE)).toBeLessThan(html.indexOf('模型写的说明'));
    expect(html).not.toContain(RECHECK_FAILED_NOTE);
  });

  it('改出新冲突时标上；别的分析结论上的重算结果作废', () => {
    const clean = [AMOUNT_OK];
    const outcome = nextOutcome(null, clean, fresh(AMOUNT_CONFLICT));
    expect(
      statusOf(
        liveValidationsView(clean, { paid_amount: '1' }, outcome).validations,
        'paid_amount',
      ),
    ).toBe('conflict');
    // 断点往返后换了一份分析结论：旧的重算结果不再用，按当前分析时的结论
    expect(liveValidationsView(BASE, { paid_amount: '1' }, outcome).validations).toBe(BASE);
  });

  it('后端这次没算的提醒保留分析时的结论，顺序不变', () => {
    expect(mergeValidations(BASE, [QTY_CONFIRMED, AMOUNT_OK]).map((c) => c.message)).toEqual([
      '金额对得上',
      QTY_CONFIRMED.message,
      '缺验收报告',
    ]);
    const extra = check('unpaid_total_match');
    expect(mergeValidations(BASE, [extra]).at(-1)).toBe(extra);
  });

  it('快速连续修改：只按最后一次停顿发请求', async () => {
    const recheck = vi.fn(async () => fresh(AMOUNT_OK));
    const cancel = scheduleRecheck({
      original: FIELDS,
      edits: { total_amount: '1' },
      recheck,
      onDone: vi.fn(),
      onFail: vi.fn(),
    });
    await vi.advanceTimersByTimeAsync(300);
    cancel();
    scheduleRecheck({
      original: FIELDS,
      edits: { total_amount: '894934' },
      recheck,
      onDone: vi.fn(),
      onFail: vi.fn(),
    });
    await vi.advanceTimersByTimeAsync(RECHECK_DELAY_MS);
    expect(recheck).toHaveBeenCalledTimes(1);
    expect((recheck.mock.calls[0] as unknown as [ExtractedFields])[0].total_amount).toMatchObject({
      value: '894934',
    });
  });
});

describe('旧响应不覆盖新响应', () => {
  it('旧请求晚到（成功或失败）都丢弃，并被中止', async () => {
    const first = deferred();
    const second = deferred();
    const signals: AbortSignal[] = [];
    const recheck = vi
      .fn()
      .mockImplementationOnce(
        (_f: ExtractedFields, _o: EditedOriginals, s: AbortSignal) => (
          signals.push(s),
          first.promise
        ),
      )
      .mockImplementationOnce(
        (_f: ExtractedFields, _o: EditedOriginals, s: AbortSignal) => (
          signals.push(s),
          second.promise
        ),
      );
    const onDone = vi.fn();
    const onFail = vi.fn();

    const cancelFirst = scheduleRecheck({
      original: FIELDS,
      edits: { total_amount: '1' },
      recheck,
      onDone,
      onFail,
    });
    await vi.advanceTimersByTimeAsync(RECHECK_DELAY_MS);
    cancelFirst(); // 律师又改了一处
    scheduleRecheck({
      original: FIELDS,
      edits: { total_amount: '894934' },
      recheck,
      onDone,
      onFail,
    });
    await vi.advanceTimersByTimeAsync(RECHECK_DELAY_MS);

    second.resolve(fresh(AMOUNT_OK));
    await vi.advanceTimersByTimeAsync(0);
    first.resolve(fresh(AMOUNT_CONFLICT)); // 旧请求晚到
    await vi.advanceTimersByTimeAsync(0);
    expect(onDone).toHaveBeenCalledTimes(1);
    expect(onDone).toHaveBeenCalledWith(fresh(AMOUNT_OK));
    expect(signals[0].aborted).toBe(true);
    expect(signals[1].aborted).toBe(false);

    const third = deferred();
    recheck.mockImplementationOnce(() => third.promise);
    const cancelThird = scheduleRecheck({
      original: FIELDS,
      edits: { total_amount: '2' },
      recheck,
      onDone,
      onFail,
    });
    await vi.advanceTimersByTimeAsync(RECHECK_DELAY_MS);
    cancelThird();
    third.reject(new Error('网络连接失败'));
    await vi.advanceTimersByTimeAsync(0);
    expect(onFail).not.toHaveBeenCalled();
  });
});

describe('接口失败', () => {
  it('保留上一次的结论，面板提示「可能不是最新」', async () => {
    const onFail = vi.fn();
    scheduleRecheck({
      original: FIELDS,
      edits: { total_amount: '894934' },
      recheck: async () => {
        throw new Error('重新校验失败（HTTP 500）');
      },
      onDone: vi.fn(),
      onFail,
    });
    await vi.advanceTimersByTimeAsync(RECHECK_DELAY_MS);
    expect(onFail).toHaveBeenCalledTimes(1);

    const edits = { total_amount: '894934' };
    // 从没成功过：保留分析时的结论
    const never = liveValidationsView(BASE, edits, nextOutcome(null, BASE, null));
    expect(never).toEqual({ validations: BASE, edited: true, stale: true });
    // 上一次成功过：保留那一次的结论
    const ok: RecheckOutcome = nextOutcome(null, BASE, fresh(AMOUNT_OK));
    const later = liveValidationsView(BASE, edits, nextOutcome(ok, BASE, null));
    expect(later.validations).toEqual(ok.validations);
    expect(later.stale).toBe(true);

    const html = renderToStaticMarkup(
      createElement(ValidationReport, {
        report: '说明',
        validations: never.validations,
        edited: true,
        stale: true,
      }),
    );
    expect(html).toContain(RECHECK_FAILED_NOTE);
    expect(html).toContain('金额对不上');
  });
});

describe('核对结果列哪些', () => {
  it('本案没有的情况不列；该核对却没读到的照样列出', () => {
    const skipped = (key: string, passed: boolean, message: string): ValidationCheck => ({
      ...AMOUNT_OK,
      key,
      passed,
      applicable: false,
      message,
    });
    const html = renderToStaticMarkup(
      createElement(ValidationReport, {
        report: '',
        validations: [
          skipped('strategic_dispute', true, '争议条款未转引战略合同。'),
          skipped('amount_reconcile', false, '金额没有读全，未核对。'),
        ],
      }),
    );
    expect(html).not.toContain('未转引战略合同');
    expect(html).toContain('金额没有读全，未核对。');
  });
});

describe('没有修改', () => {
  it('不调接口，显示分析时的结论，不加提示', async () => {
    const recheck = vi.fn(async () => fresh(AMOUNT_OK));
    scheduleRecheck({ original: FIELDS, edits: {}, recheck, onDone: vi.fn(), onFail: vi.fn() });
    await vi.advanceTimersByTimeAsync(RECHECK_DELAY_MS * 4);
    expect(recheck).not.toHaveBeenCalled();
    expect(liveValidationsView(BASE, {}, nextOutcome(null, BASE, fresh(AMOUNT_OK)))).toEqual({
      validations: BASE,
      edited: false,
      stale: false,
    });
    const html = renderToStaticMarkup(
      createElement(ValidationReport, { report: '说明', validations: BASE }),
    );
    expect(html).not.toContain(REPORT_OUTDATED_NOTE);
    expect(html).not.toContain(RECHECK_FAILED_NOTE);
  });
});

describe('recheckValidations', () => {
  it('POST /api/validate，带当前字段、律师改过的字段原来的样子与会话编号，返回新结论', async () => {
    const fetchMock = vi.fn(
      async () => new Response(JSON.stringify({ validations: [AMOUNT_OK] }), { status: 200 }),
    );
    vi.stubGlobal('fetch', fetchMock);
    const originals = { paid_amount: FIELDS.paid_amount };
    expect(await recheckValidations(FIELDS, originals, 'a'.repeat(32))).toEqual(fresh(AMOUNT_OK));
    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe('/api/validate');
    expect(init.method).toBe('POST');
    expect(JSON.parse(String(init.body))).toEqual({
      validated_json: FIELDS,
      run_id: 'a'.repeat(32),
      edited_originals: originals,
    });
  });

  it('失败时抛中文错误', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => new Response(JSON.stringify({ detail: '请先登录' }), { status: 401 })),
    );
    await expect(recheckValidations(FIELDS, {}, undefined)).rejects.toThrow('请先登录');
  });
});

describe('重点提示', () => {
  it('律师改过字段后上方加提示，列表内容不重写；没改时不加', () => {
    const edited = renderToStaticMarkup(
      createElement(HighlightList, { highlightList: '- 金额不一致', edited: true }),
    );
    expect(edited).toContain(HIGHLIGHT_OUTDATED_NOTE);
    expect(edited.indexOf(HIGHLIGHT_OUTDATED_NOTE)).toBeLessThan(edited.indexOf('金额不一致'));
    const plain = renderToStaticMarkup(
      createElement(HighlightList, { highlightList: '- 金额不一致' }),
    );
    expect(plain).toContain('金额不一致');
    expect(plain).not.toContain(HIGHLIGHT_OUTDATED_NOTE);
  });
});
