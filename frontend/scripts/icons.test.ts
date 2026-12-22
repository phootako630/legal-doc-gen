// 站点图标一致性测试：public/ 下的图标产物必须由 src/lib/scales-glyph.ts 经 pnpm icons 生成且未被手改。
// 只读文件、算哈希，不需要浏览器（渲染只在本地运行生成脚本时用到）。
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';

import { faviconSvg } from '../src/lib/scales-glyph.ts';
import {
  ICON_FILES,
  PUBLIC_DIR,
  SVG_ICON_FILE,
  iconSourceHash,
  parseManifest,
  readManifest,
  sha256,
} from './icon-assets.ts';

const REGENERATE = '运行 pnpm icons（在 frontend/ 下）重新生成图标并提交产物与清单';

describe('站点图标与唯一来源 src/lib/scales-glyph.ts 一致', () => {
  it('public/favicon.svg 与模块生成的内容逐字相同', () => {
    const onDisk = readFileSync(join(PUBLIC_DIR, SVG_ICON_FILE), 'utf8');
    expect(
      onDisk,
      `public/${SVG_ICON_FILE} 与 faviconSvg('rounded') 的输出不同：图形改了没重新生成，` +
        `或有人手改了产物。不要手改 public/ 下的图标，改 src/lib/scales-glyph.ts 后${REGENERATE}`,
    ).toBe(faviconSvg('rounded'));
  });

  it('清单里的源哈希与当前模块输出一致', () => {
    expect(
      readManifest().source,
      'scripts/icons.manifest.json 的源哈希与当前生成源不一致：改了 src/lib/scales-glyph.ts 的图形、' +
        '底色或布局，scripts/icon-assets.ts 的产物规格，或 scripts/generate-icons.ts、image-encode.ts' +
        '（连注释也算）后没重新生成 favicon.ico / apple-touch-icon.png。' +
        REGENERATE,
    ).toBe(iconSourceHash());
  });

  it('三个产物文件的 sha256 与清单一致', () => {
    // 清单缺文件、多文件或值类型不对时 readManifest 已抛出带修法的错误
    const recorded = readManifest().files;
    const changed = ICON_FILES.filter(
      (file) => sha256(readFileSync(join(PUBLIC_DIR, file))) !== recorded[file],
    );
    expect(
      changed,
      '列出的 public/ 产物与清单记录的哈希不同：产物被手改过，或换了产物没更新清单。' +
        `不要手改 public/ 下的图标，${REGENERATE}`,
    ).toEqual([]);
  });

  it('生成的 SVG 注释里没有 --', () => {
    // XML 注释里不允许出现 --：出现时整个 SVG 解析失败，浏览器标签页图标直接不显示
    const comments = faviconSvg('rounded').match(/<!--([\s\S]*?)-->/g) ?? [];
    const bad = comments.filter((c) => c.slice(4, -3).includes('--'));
    expect(
      bad,
      'src/lib/scales-glyph.ts 写进 SVG 的注释含 --，SVG 会解析失败；改掉注释文字后' + REGENERATE,
    ).toEqual([]);
  });
});

describe('清单结构校验 parseManifest', () => {
  const files = Object.fromEntries(ICON_FILES.map((f) => [f, 'a'.repeat(64)]));
  const valid = { note: '说明', source: 'b'.repeat(64), files };
  const without = (key: string): Record<string, unknown> =>
    Object.fromEntries(Object.entries(valid).filter(([k]) => k !== key));
  const withFiles = (patch: Record<string, unknown>) => ({
    ...valid,
    files: { ...files, ...patch },
  });
  const missingIco = {
    ...valid,
    files: Object.fromEntries(Object.entries(files).filter(([f]) => f !== 'favicon.ico')),
  };

  it('结构正确时原样返回', () => {
    expect(parseManifest(valid)).toEqual(valid);
  });

  it.each([
    ['顶层不是对象', null, '顶层不是对象'],
    ['顶层是数组', [], '顶层不是对象'],
    ['缺 source', without('source'), 'source 缺失或不是字符串'],
    ['source 不是字符串', { ...valid, source: 123 }, 'source 缺失或不是字符串'],
    ['缺 files', without('files'), 'files 缺失或不是对象'],
    ['files 是数组', { ...valid, files: [] }, 'files 缺失或不是对象'],
    ['缺一个产物', missingIco, '缺少 files.favicon.ico'],
    ['产物哈希不是字符串', withFiles({ 'favicon.svg': 1 }), 'files.favicon.svg 不是字符串'],
    ['多出产物', withFiles({ 'extra.png': 'c' }), 'files 里多出 extra.png'],
  ])('%s：抛出并提示运行 pnpm icons', (_name, raw, problem) => {
    expect(() => parseManifest(raw)).toThrow(problem);
    expect(() => parseManifest(raw)).toThrow('pnpm icons');
  });
});
