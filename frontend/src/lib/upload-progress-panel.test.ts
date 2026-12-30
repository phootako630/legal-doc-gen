// 上传进度面板：识别扫描件首页时的说明照实写（#604）。数据全部虚构
import { describe, expect, it } from 'vitest';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { UploadProgressPanel } from '@/components/upload/UploadProgressPanel';

describe('UploadProgressPanel', () => {
  it('识别首页时写处理了几份、为什么识别，不承诺时间', () => {
    const html = renderToStaticMarkup(
      createElement(UploadProgressPanel, {
        progress: {
          active: true,
          filename: '001.pdf',
          file_index: 2,
          total_files: 8,
          stage: 'OCR识别中',
          done_pages: 3,
          total_pages: 7,
        },
      }),
    );
    expect(html).toContain('正在识别扫描件：001.pdf');
    expect(html).toContain('已处理 3/7 份（只看扫描件的首页，用来判断材料类型）');
    expect(html).not.toContain('分钟');
  });
});
