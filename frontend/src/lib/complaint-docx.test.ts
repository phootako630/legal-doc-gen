// 起诉状 Word 文件：下载的就是生成时拿到的那份、不再发请求；文件名带当事人、后缀 .docx（数据均为虚构）
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { generateComplaint } from './api';
import { downloadComplaint } from './complaint-docx';
import type { ExtractedFields } from './types';

const TEXT = '民 事 起 诉 状\n原告：⟦虚构电梯有限公司⟧\n被告：⟦⚠️ 待核实：虚构置业有限公司⟧';
// 含 0x00、0xff 等字节：按文本解会损坏
const BYTES = Uint8Array.from({ length: 256 }, (_, i) => i);
const REPLY = {
  complaint_text: TEXT,
  paragraphs: [{ kind: 'title', text: '民 事 起 诉 状' }],
  docx_base64: Buffer.from(BYTES).toString('base64'),
};

/** 浏览器存下的文件 */
let saved: Array<{ name: string; blob: Blob }>;
const revoke = vi.fn();

const reply = (body: object) => {
  const fetchMock = vi.fn(async () => new Response(JSON.stringify(body)));
  vi.stubGlobal('fetch', fetchMock);
  return fetchMock;
};
const generate = () => generateComplaint({} as ExtractedFields, 'a'.repeat(32), 1);

beforeEach(() => {
  vi.useFakeTimers({ now: new Date(2026, 11, 23) });
  saved = [];
  const blobs = new Map<string, Blob>();
  vi.spyOn(URL, 'createObjectURL').mockImplementation((blob) => {
    const url = `blob:${blobs.size}`;
    blobs.set(url, blob as Blob);
    return url;
  });
  vi.spyOn(URL, 'revokeObjectURL').mockImplementation(revoke);
  const link = {
    href: '',
    download: '',
    click: () => saved.push({ name: link.download, blob: blobs.get(link.href)! }),
  };
  const body = { appendChild: vi.fn(), removeChild: vi.fn() };
  vi.stubGlobal('document', { createElement: () => link, body });
});

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

it('下载存的是生成时拿到的文件，不再发请求', async () => {
  reply(REPLY);
  const complaint = await generate();
  expect(complaint).toMatchObject({ text: TEXT, paragraphs: REPLY.paragraphs });

  const offline = vi.fn().mockRejectedValue(new TypeError('Failed to fetch'));
  vi.stubGlobal('fetch', offline);
  downloadComplaint(complaint);
  downloadComplaint(complaint); // 可以重复下载

  expect(offline).not.toHaveBeenCalled();
  expect(saved.map((f) => f.name)).toEqual(
    Array(2).fill('虚构电梯有限公司诉虚构置业有限公司起诉状_20261223.docx'),
  );
  for (const { blob } of saved) {
    expect(blob.type).toContain('wordprocessingml.document');
    expect(new Uint8Array(await blob.arrayBuffer())).toEqual(BYTES);
  }
  expect(revoke.mock.calls).toEqual([['blob:0'], ['blob:1']]);
});

it.each([
  [
    '仲 裁 申 请 书\n申请人：⟦虚构电梯有限公司⟧\n被申请人：⟦虚构商业有限公司⟧',
    '虚构电梯有限公司诉虚构商业有限公司仲裁申请书_20261223.docx',
  ],
  ['民 事 起 诉 状\n原告：⟦虚构电梯有限公司⟧\n被告：⟦【待补充】⟧', '起诉状_20261223.docx'],
])('文件名：%s', (text, name) => {
  downloadComplaint({ text, paragraphs: [], docx: new Blob() });
  expect(saved[0].name).toBe(name);
});

it('后端没给 Word 文件（还是旧版本）：当场说明，不进预览页', async () => {
  reply({ complaint_text: TEXT });
  await expect(generate()).rejects.toThrow('没有收到 Word 文件');
});
