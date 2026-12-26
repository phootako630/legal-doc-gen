// 定稿：各种状态显示什么入口和文字、上传前的文件检查、可能传错案件时先问律师（数据均为虚构）
import { describe, expect, it, vi } from 'vitest';
import {
  alreadySubmitted,
  FINAL_DRAFT_NOTICE,
  finalDraftFileError,
  finalDraftView,
  LATE_DRAFT_NOTICE,
  lateDraftView,
  pendingOrNone,
  showsPending,
  submittedElsewhereView,
  uploadConfirmed,
  withoutCase,
} from './final-draft';
import { RequestError } from './request';
import type { FinalDraft } from './types';

const AT = Date.parse('2026-12-25T15:20:00+08:00') / 1000;
const TODAY = '2026-12-25';
const view = (status: FinalDraft['status']) =>
  finalDraftView({ status, at: status === 'none' ? null : AT }, TODAY);

describe('各种状态的入口和文字', () => {
  it('功能没开、或这个案件不能交：不显示入口', () => {
    expect(finalDraftView(null, TODAY)).toBeNull();
    expect(finalDraftView(undefined, TODAY)).toBeNull(); // 升级途中旧后端没有这一项
  });

  it('还没交：可以上传，也可以标记未修改；列表里不催', () => {
    expect(view('none')).toEqual({
      status: '还没有交定稿',
      tone: 'muted',
      entry: '交定稿',
      listHint: null,
      upload: '上传定稿',
      canMarkUnmodified: true,
      withdraw: null,
    });
  });

  it('已上传：写明收到的时间，可以重新上传、撤回', () => {
    expect(view('uploaded')).toMatchObject({
      status: '已收到定稿（12月25日 15:20）',
      tone: 'done',
      listHint: '已收到定稿',
      upload: '重新上传',
      canMarkUnmodified: false,
      withdraw: '撤回定稿',
    });
  });

  it('已标记未修改：后来又改了，仍能上传', () => {
    expect(view('unmodified')).toMatchObject({
      status: '已标记「未修改，直接使用」（12月25日 15:20）',
      upload: '上传定稿',
      canMarkUnmodified: false,
      withdraw: '撤回标记',
    });
  });

  it('交过之后又重新生成：提示重新上传，也可以改标未修改', () => {
    const outdated = view('outdated');
    expect(outdated).toMatchObject({
      tone: 'warn',
      upload: '重新上传',
      canMarkUnmodified: true,
      withdraw: '撤回',
    });
    expect(outdated?.status).toContain('重新生成');
    expect(outdated?.listHint).toContain('重新');
  });

  it('写明系统全文什么时候存、撤回删不删它、什么时候起不能再撤回', () => {
    const text = FINAL_DRAFT_NOTICE.join('');
    for (const part of [
      '不交定稿也会存',
      '「我的案件」',
      '不会删除系统生成的全文',
      '不能再更换或撤回',
    ]) {
      expect(text).toContain(part);
    }
    expect(text).not.toContain('联系管理员'); // 管理员删不了，不能让律师去找
  });

  it('上传前写明用途、保留多久、谁能看到、不交也行', () => {
    const text = FINAL_DRAFT_NOTICE.join('');
    for (const part of ['只用于', '180 天', '其他律师和管理员都看不到', '维护者', '不交也不影响']) {
      expect(text).toContain(part);
    }
  });
});

describe('案件到期后补传', () => {
  const EXPIRED = { run_id: 'a', defendant: '虚构公司', project_site: '', generated_at: AT };
  const NONE = { cases: [], complete: true };
  const late = (status: FinalDraft['status']) =>
    lateDraftView({ status, at: status === 'none' ? null : AT }, TODAY);

  it('还没交：与到期前一样，可以上传、标记未修改', () => {
    expect(late('none')).toEqual(view('none'));
  });

  it.each(['uploaded', 'unmodified'] as const)('交上以后（%s）：写明收到了，不能再换、不能撤回', (status) => {
    expect(late(status)).toMatchObject({
      status: view(status)?.status,
      tone: 'done',
      upload: null,
      canMarkUnmodified: false,
      withdraw: null,
    });
  });

  it('交之前写明：交上后不能再换或撤回、保留多久、谁能看到', () => {
    const text = LATE_DRAFT_NOTICE.join('');
    for (const part of [
      '上传或标记「未修改」后',
      '不能再更换或撤回',
      '180 天',
      '补传不延长',
      '只用于',
      '其他律师和管理员都看不到',
      '维护者',
    ]) {
      expect(text).toContain(part);
    }
    // 到期后做不到的不能写；提前删除还没有定下来由谁受理，不承诺
    for (const wrong of ['可以重新上传', '也可以撤回', '不影响下载', '联系', '提前删除']) {
      expect(text).not.toContain(wrong);
    }
  });

  it('到期前的说明写明到期后还能补传，但已经交的不能再动', () => {
    const text = FINAL_DRAFT_NOTICE.join('');
    expect(text).toContain('「待补传定稿」');
    expect(text).toContain('不能再更换或撤回');
  });

  it('功能没开、或后端还是旧版：当作没有待补传的；其他错误照常抛出', async () => {
    const data = { cases: [EXPIRED], complete: false };
    expect(await pendingOrNone(async () => data)).toEqual(data);
    const missing = new RequestError('不存在', null, 404);
    expect(await pendingOrNone(vi.fn().mockRejectedValue(missing))).toEqual(NONE);
    const broken = new RequestError('读取失败', null, 500);
    await expect(pendingOrNone(vi.fn().mockRejectedValue(broken))).rejects.toBe(broken);
    const offline = new Error('网络连接失败');
    await expect(pendingOrNone(vi.fn().mockRejectedValue(offline))).rejects.toBe(offline);
  });

  it('待补传一栏：有案件、或没有列全才显示；没有要补传的不显示', () => {
    expect(showsPending({ cases: [EXPIRED], complete: true }, null, false)).toBe(true);
    expect(showsPending({ cases: [], complete: false }, null, false)).toBe(true);
    expect(showsPending(NONE, null, false)).toBe(false);
    expect(showsPending(NONE, '读取失败', false)).toBe(false); // 上一次取到时没有
  });

  it('待补传一栏：一次都没取到时要说明；还在读、或断网已在上面说明的不显示', () => {
    expect(showsPending(null, '读取失败', false)).toBe(true);
    expect(showsPending(null, '网络连接失败', true)).toBe(false);
    expect(showsPending(null, null, false)).toBe(false);
  });
});

describe('补传时发现已经交过', () => {
  const REASON = '这个案件已经交过定稿，案件到期后不能再更换';

  it('认得出后端说的是已经交过，其他错误不算', () => {
    const taken = new RequestError(REASON, { reason: 'already_submitted' }, 409);
    expect(alreadySubmitted(taken)).toBe(REASON);
    const doubt = new RequestError('没有找到', { reason: 'needs_confirmation' }, 409);
    for (const err of [doubt, new RequestError('出错', null, 500), new Error('网络连接失败')]) {
      expect(alreadySubmitted(err)).toBeNull();
    }
  });

  it('窗口写明原因，不再写「还没有交」，也没有可点的提交', () => {
    const view = submittedElsewhereView(REASON);
    expect(view).toMatchObject({ status: REASON, tone: 'warn' });
    expect([view.upload, view.canMarkUnmodified, view.withdraw]).toEqual([null, false, null]);
  });
});

describe('交上、去掉以后先从待补传里移除', () => {
  const row = (run_id: string) => ({
    run_id,
    defendant: '虚构公司',
    project_site: '',
    generated_at: AT,
  });

  it.each([true, false])('只移除这一件，其余案件和是否列全（%s）不变', (complete) => {
    const data = { cases: [row('a'), row('b'), row('c')], complete };
    expect(withoutCase(data, 'b')).toEqual({ cases: [row('a'), row('c')], complete });
    expect(data.cases).toHaveLength(3); // 不改原来的
    expect(withoutCase(data, '没有这件')).toEqual(data);
  });

  it('还没取到过的仍是没取到过', () => {
    expect(withoutCase(null, 'a')).toBeNull();
  });

  it('移除最后一件后不显示这一栏，随后没读到也一样', () => {
    const left = withoutCase({ cases: [row('a')], complete: true }, 'a');
    expect(showsPending(left, null, false)).toBe(false);
    expect(showsPending(left, '读取失败', false)).toBe(false);
  });
});

describe('上传前的文件检查', () => {
  const MB = 1024 * 1024;
  it.each([
    ['虚构定稿.docx', 50_000, null],
    ['虚构定稿.DOCX', 20 * MB, null],
    ['虚构定稿.doc', 50_000, '另存为'],
    ['虚构定稿.pdf', 50_000, '只收 Word（.docx）'],
    ['虚构定稿.wps', 50_000, '另存为'],
    ['虚构定稿.docx', 0, '空文件'],
    ['虚构定稿.docx', 20 * MB + 1, '20 MB'],
  ])('%s（%i 字节）', (name, size, reason) => {
    const error = finalDraftFileError({ name, size });
    if (reason === null) expect(error).toBeNull();
    else expect(error).toContain(reason);
  });
});

describe('可能传成了别的案件', () => {
  const saved: FinalDraft = { status: 'uploaded', at: AT };
  const doubt = new RequestError('没有找到本案的合同编号', { reason: 'needs_confirmation' });

  it('认得出是本案的，直接存上，不问', async () => {
    const ask = vi.fn();
    const send = vi.fn().mockResolvedValue(saved);
    expect(await uploadConfirmed(send, ask)).toEqual(saved);
    expect(send.mock.calls).toEqual([[false]]);
    expect(ask).not.toHaveBeenCalled();
  });

  it('认不出的先问律师，确认后带上确认再传', async () => {
    const send = vi.fn().mockRejectedValueOnce(doubt).mockResolvedValueOnce(saved);
    const ask = vi.fn().mockResolvedValue(true);
    expect(await uploadConfirmed(send, ask)).toEqual(saved);
    expect(ask).toHaveBeenCalledWith('没有找到本案的合同编号');
    expect(send.mock.calls).toEqual([[false], [true]]);
  });

  it('律师说不是：不再传，返回 null', async () => {
    const send = vi.fn().mockRejectedValue(doubt);
    expect(await uploadConfirmed(send, async () => false)).toBeNull();
    expect(send).toHaveBeenCalledTimes(1);
  });

  it('其他错误照常抛出，不当成要确认', async () => {
    const ask = vi.fn();
    const broken = new RequestError('文件已损坏', { detail: '文件已损坏' });
    await expect(uploadConfirmed(vi.fn().mockRejectedValue(broken), ask)).rejects.toBe(broken);
    await expect(
      uploadConfirmed(vi.fn().mockRejectedValue(new Error('网络连接失败')), ask),
    ).rejects.toThrow('网络连接失败');
    expect(ask).not.toHaveBeenCalled();
  });
});
