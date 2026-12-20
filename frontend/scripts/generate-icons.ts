// 站点图标生成脚本（pnpm icons）：从唯一来源 src/lib/scales-glyph.ts 重新生成 public/ 下的
// favicon.svg、favicon.ico、apple-touch-icon.png，并写清单 scripts/icons.manifest.json（源哈希与产物哈希），
// 供 scripts/icons.test.ts 检查产物没过期、没被手改。
//
// 只有重新生成图标时才需要 Playwright 及其 chromium：它不在 package.json 依赖里，CI 与构建都用不到。
// 运行前须能 require('playwright')（例如全局安装并把全局 node_modules 加进 NODE_PATH），浏览器已装好。
// 本脚本直接用 Node 运行 TypeScript（类型剥离，需 Node 22.6 及以上）。
import { Buffer } from 'node:buffer';
import { writeFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { join } from 'node:path';

import { faviconSvg, type FaviconShape } from '../src/lib/scales-glyph.ts';
import {
  ICON_FILES,
  MANIFEST_NOTE,
  MANIFEST_PATH,
  PUBLIC_DIR,
  RASTER_ICONS,
  SVG_ICON_FILE,
  iconSourceHash,
  sha256,
  type IconManifest,
} from './icon-assets.ts';
import { encodeIco, encodePng } from './image-encode.ts';

// 只声明用到的 Playwright 接口：playwright 不是项目依赖，没有它的类型
interface Page {
  evaluate<R, A>(fn: (arg: A) => Promise<R>, arg: A): Promise<R>;
}
interface Browser {
  newPage(): Promise<Page>;
  close(): Promise<void>;
}
interface Playwright {
  chromium: { launch(): Promise<Browser> };
}

/** 在浏览器里把 SVG 画到 size×size 画布上，取回逐行 RGBA 像素（未预乘透明度） */
async function renderRgba(page: Page, svg: string, size: number): Promise<Uint8Array> {
  const pixels = await page.evaluate(
    async ({ svg, size }) => {
      const img = new Image();
      img.src = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`;
      await new Promise((resolve, reject) => {
        img.onload = resolve;
        img.onerror = () => reject(new Error('浏览器无法解析图标 SVG'));
      });
      const canvas = document.createElement('canvas');
      canvas.width = size;
      canvas.height = size;
      const ctx = canvas.getContext('2d');
      if (!ctx) throw new Error('浏览器不支持 canvas 2d');
      ctx.drawImage(img, 0, 0, size, size);
      return Array.from(ctx.getImageData(0, 0, size, size).data);
    },
    { svg, size },
  );
  return Uint8Array.from(pixels);
}

interface RenderedPng {
  size: number;
  png: Buffer;
}

async function renderRaster(
  page: Page,
  shape: FaviconShape,
  sizes: readonly number[],
): Promise<RenderedPng[]> {
  const svg = faviconSvg(shape);
  // 圆角图四角透明，保留透明通道；方形满底不透明，写成 RGB
  const alpha = shape === 'rounded';
  const images: RenderedPng[] = [];
  for (const size of sizes) {
    images.push({ size, png: encodePng(await renderRgba(page, svg, size), size, alpha) });
  }
  return images;
}

function loadPlaywright(): Playwright {
  try {
    return createRequire(import.meta.url)('playwright') as Playwright;
  } catch (err) {
    throw new Error(
      '找不到 playwright：重新生成图标需要它（不在项目依赖里）。请全局安装 playwright 及其 chromium，' +
        `并把全局 node_modules 目录加进 NODE_PATH 后重试。原始错误：${(err as Error).message}`,
    );
  }
}

async function main(): Promise<void> {
  const outputs = new Map<string, Buffer>();
  outputs.set(SVG_ICON_FILE, Buffer.from(faviconSvg('rounded'), 'utf8'));

  const { chromium } = loadPlaywright();
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage();
    for (const icon of RASTER_ICONS) {
      const isIco = icon.file.endsWith('.ico');
      if (!isIco && icon.sizes.length !== 1) {
        throw new Error(`${icon.file} 是单张 PNG，只能有一个尺寸`);
      }
      const images = await renderRaster(page, icon.shape, icon.sizes);
      outputs.set(icon.file, isIco ? encodeIco(images) : images[0].png);
    }
  } finally {
    await browser.close();
  }

  const manifest: IconManifest = { note: MANIFEST_NOTE, source: iconSourceHash(), files: {} };
  for (const file of ICON_FILES) {
    const data = outputs.get(file);
    if (!data) throw new Error(`没有生成 ${file}`);
    writeFileSync(join(PUBLIC_DIR, file), data);
    manifest.files[file] = sha256(data);
    console.log(`已生成 public/${file}（${data.length} 字节）`);
  }
  writeFileSync(MANIFEST_PATH, `${JSON.stringify(manifest, null, 2)}\n`);
  console.log('已更新 scripts/icons.manifest.json');
}

await main();
