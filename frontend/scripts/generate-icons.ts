// 站点图标生成脚本（pnpm icons）：从唯一来源 src/lib/scales-glyph.ts 重新生成 public/ 下的
// favicon.svg、favicon.ico、apple-touch-icon.png，并写清单 scripts/icons.manifest.json（源哈希与产物哈希），
// 供 scripts/icons.test.ts 检查产物没过期、没被手改。
//
// 渲染用 Playwright 的 chromium（devDependency）。只有重新生成图标时才会启动浏览器，CI、测试与构建都不用；
// pnpm install 不会下载浏览器，在新机器上首次运行前先执行 pnpm exec playwright install chromium。
// 本脚本直接用 Node 运行 TypeScript（类型剥离，需 Node 22.6 及以上，见 package.json 的 engines）。
import { Buffer } from 'node:buffer';
import { writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { chromium, type Page } from 'playwright';

import { faviconSvg } from '../src/lib/scales-glyph.ts';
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
  type RasterIcon,
} from './icon-assets.ts';
import { encodeIco, encodePng } from './image-encode.ts';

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

/** 渲染一个位图产物并按其格式编码 */
async function renderRaster(page: Page, icon: RasterIcon): Promise<Buffer> {
  const svg = faviconSvg(icon.shape);
  // 圆角图四角透明，保留透明通道；方形满底不透明，写成 RGB
  const alpha = icon.shape === 'rounded';
  const png = async (size: number) => encodePng(await renderRgba(page, svg, size), size, alpha);
  switch (icon.format) {
    case 'png':
      return png(icon.size);
    case 'ico': {
      const images: { size: number; png: Buffer }[] = [];
      for (const size of icon.sizes) images.push({ size, png: await png(size) });
      return encodeIco(images);
    }
  }
}

async function main(): Promise<void> {
  const outputs = new Map<string, Buffer>();
  outputs.set(SVG_ICON_FILE, Buffer.from(faviconSvg('rounded'), 'utf8'));

  const browser = await chromium.launch();
  try {
    const page = await browser.newPage();
    for (const icon of RASTER_ICONS) outputs.set(icon.file, await renderRaster(page, icon));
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
