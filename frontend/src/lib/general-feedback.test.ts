// 意见反馈请求体构造（#324）：自动带步骤与会话号、没有会话不带、只输出规定字段、空说明与超长说明被拦下
import { describe, expect, it } from 'vitest';
import { buildGeneralFeedback, GENERAL_FEEDBACK_MAX_LENGTH } from './general-feedback';

const RUN = 'a'.repeat(32);

describe('意见反馈请求体', () => {
  it('自动带上所在步骤与会话号，说明去掉首尾空白', () => {
    const got = buildGeneralFeedback({
      category: 'hard_to_use',
      comment: '  预览页下载 Word 没反应\n',
      step: 'preview',
      runId: RUN,
    });
    expect(got).toEqual({
      ok: true,
      body: { category: 'hard_to_use', step: 'preview', run_id: RUN, comment: '预览页下载 Word 没反应' },
    });
  });

  it('没有会话（还没开始分析）时不带会话号', () => {
    for (const runId of [undefined, null, '']) {
      const got = buildGeneralFeedback({ category: 'bug', comment: '上传卡住', step: 'upload', runId });
      expect(got).toEqual({ ok: true, body: { category: 'bug', step: 'upload', comment: '上传卡住' } });
    }
  });

  it('输出的字段不多于规定的四个，格式不对的会话号不带', () => {
    const input = {
      category: 'suggestion' as const,
      comment: '希望能批量上传',
      step: 'other' as const,
      runId: 'not-a-run-id',
      username: '冒名',
      extra: '虚构置业有限公司',
    };
    const got = buildGeneralFeedback(input);
    expect(got.ok).toBe(true);
    if (got.ok) {
      expect(Object.keys(got.body).sort()).toEqual(['category', 'comment', 'step']);
      expect(JSON.stringify(got.body)).not.toContain('虚构');
    }
    const withRun = buildGeneralFeedback({ ...input, runId: RUN });
    if (withRun.ok) {
      expect(Object.keys(withRun.body).sort()).toEqual(['category', 'comment', 'run_id', 'step']);
    }
  });

  it('空说明、只有空白的说明被拦下', () => {
    for (const comment of ['', '   \n\t ']) {
      expect(buildGeneralFeedback({ category: 'bug', comment, step: 'review' })).toEqual({
        ok: false,
        error: '请填写说明',
      });
    }
  });

  it('超长说明被拦下并告知上限，不悄悄截断', () => {
    const long = '长'.repeat(GENERAL_FEEDBACK_MAX_LENGTH + 1);
    const got = buildGeneralFeedback({ category: 'bug', comment: long, step: 'review' });
    expect(got).toEqual({ ok: false, error: '说明不能超过 1000 字（当前 1001 字），请删减后再提交' });
    const atLimit = buildGeneralFeedback({
      category: 'bug',
      comment: ` ${'长'.repeat(GENERAL_FEEDBACK_MAX_LENGTH)} `,
      step: 'review',
    });
    expect(atLimit.ok).toBe(true);
  });

  it('没选分类时提示选择', () => {
    expect(buildGeneralFeedback({ category: null, comment: '说明', step: 'upload' })).toEqual({
      ok: false,
      error: '请选择一个分类',
    });
  });
});
