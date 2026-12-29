// 起诉状预览：各段落类型的版式、标记着色与显示文字、受理机构下划线范围（数据均为虚构）
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { ComplaintPreview } from '@/components/preview/ComplaintPreview';
import { countComplaintMarks } from './complaint-marks';
import type { ComplaintParagraph, ParagraphKind } from './types';

const render = (...paragraphs: ComplaintParagraph[]) =>
  renderToStaticMarkup(createElement(ComplaintPreview, { paragraphs }));
/** 页面上看到的文字 */
const visible = (html: string) => html.replace(/<[^>]*>/g, '');

describe('版式', () => {
  // 与 #379「版式」表一致；没写的就是默认：顶格、靠左、不加粗
  const styles: Record<ParagraphKind, string> = {
    title: 'text-align:center;font-size:1.7142857142857142em',
    party: 'font-weight:bold',
    party_detail: 'text-indent:3em',
    heading: 'font-weight:bold',
    claim: 'text-indent:2em',
    body: 'text-align:justify;text-indent:2em',
    salutation: 'text-indent:2em',
    addressee: '',
    signature: 'text-align:right',
    date: 'text-align:right',
    blank: '',
  };

  it.each(Object.entries(styles))('%s', (kind, style) => {
    const html = render({ kind: kind as ParagraphKind, text: '虚构文字' });
    expect(html.match(/<p(?: style="([^"]*)")?>/)?.[1] ?? '').toBe(style);
  });

  it('只看段落类型，不看文字像什么', () => {
    const [heading, body] = ['heading', 'body'].map((kind) =>
      render({ kind: kind as ParagraphKind, text: '一、诉讼请求：' }),
    );
    expect(heading).toContain('font-weight:bold');
    expect(body).not.toContain('font-weight');
  });

  it('空行占一行，由后端给的 blank 段落决定', () => {
    const html = render({ kind: 'title', text: '民 事 起 诉 状' }, { kind: 'blank', text: '' });
    expect(html.match(/<p[ >]/g)).toHaveLength(2);
    expect(html).toContain('<br/>');
  });
});

describe('标记', () => {
  /** 着色的片段：[底色, 显示文字] */
  const marks = (text: string) =>
    [
      ...render({ kind: 'body', text }).matchAll(
        /<mark class="[^"]*?bg-(\w+)-100[^"]*">(.*?)<\/mark>/g,
      ),
    ].map((m) => [m[1], visible(m[2])]);

  it('填写内容、缺失、冲突、待核实各有颜色，显示文字去掉标记本身', () => {
    const text =
      '原告⟦虚构电梯有限公司⟧，代码⟦【待补充】⟧，总价⟦【高亮冲突：500000】⟧元，⟦⚠️ 待核实：2024年4月12日⟧签订';
    expect(marks(text)).toEqual([
      ['yellow', '虚构电梯有限公司'],
      ['red', '待补充'],
      ['orange', '500000'],
      ['amber', '⚠️ 2024年4月12日'],
    ]);
    expect(visible(render({ kind: 'body', text }))).toBe(
      '原告虚构电梯有限公司，代码待补充，总价500000元，⚠️ 2024年4月12日签订',
    );
  });

  it('措辞待核实：只有措辞本身着色，后面的固定文字不带进去，也不重复计数', () => {
    const text = '支付⟦⚠️ 待核实：违约金⟧（以¥⟦【待补充】⟧元为基数）';
    expect(marks(text)).toEqual([
      ['amber', '⚠️ 违约金'],
      ['red', '待补充'],
    ]);
    expect(visible(render({ kind: 'body', text }))).toBe('支付⚠️ 违约金（以¥待补充元为基数）');
    expect(countComplaintMarks(text)).toEqual({ missing: 1, conflict: 0, uncertain: 1 });
  });

  it('一个填空值里有几处标记：分别着色', () => {
    expect(marks('⟦，⚠️ 待核实：根据合同【待补充】⚠️ 待核实：约定⟧')).toEqual([
      ['yellow', '，'],
      ['amber', '⚠️ 根据合同'],
      ['red', '待补充'],
      ['amber', '⚠️ 约定'],
    ]);
  });
});

describe('受理机构下划线', () => {
  it.each([
    ['法院只划地名', '⟦南京市虚构区人民法院⟧', '南京市虚构区'],
    ['不以「人民法院」结尾的法院划整个名称', '⟦上海铁路运输法院⟧', '上海铁路运输法院'],
    ['仲裁机构划整个名称', '⟦虚构仲裁委员会⟧', '虚构仲裁委员会'],
    ['待核实：图标不划', '⟦⚠️ 待核实：南京市虚构区人民法院⟧', '南京市虚构区'],
    ['冲突', '⟦【高亮冲突：南京市虚构区人民法院】⟧', '南京市虚构区'],
    ['待补充', '⟦【待补充】⟧', '待补充'],
    ['地名待补充', '⟦【待补充】人民法院⟧', '待补充'],
  ])('%s', (_name, text, underlined) => {
    const html = render({ kind: 'addressee', text });
    expect([...html.matchAll(/<u [^>]*>(.*?)<\/u>/g)].map((m) => m[1])).toEqual([underlined]);
  });

  it('其他段落里的法院名称不划', () => {
    expect(render({ kind: 'body', text: '向⟦南京市虚构区人民法院⟧起诉' })).not.toContain('<u');
  });
});
