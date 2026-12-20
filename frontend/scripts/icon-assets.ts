// 站点图标产物清单：生成哪些文件、各自用哪种形状与尺寸，以及记录源哈希与产物哈希的清单 JSON。
// 生成脚本 generate-icons.ts 与一致性测试 icons.test.ts 共用这里，两边对「源」和「产物」的口径一致。
import { createHash } from 'node:crypto';
import { existsSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';

import { faviconSvg, type FaviconShape } from '../src/lib/scales-glyph.ts';

const FRONTEND_DIR = fileURLToPath(new URL('..', import.meta.url));
export const PUBLIC_DIR = join(FRONTEND_DIR, 'public');
export const MANIFEST_PATH = join(FRONTEND_DIR, 'scripts', 'icons.manifest.json');

/** 位图产物：由对应形状的 SVG 按各尺寸渲染；一个尺寸写 PNG，多个尺寸打包成 ICO */
export interface RasterIcon {
  file: string;
  shape: FaviconShape;
  sizes: readonly number[];
}

export const SVG_ICON_FILE = 'favicon.svg';

export const RASTER_ICONS: readonly RasterIcon[] = [
  // 旧浏览器与书签栏用 .ico；16/32 是标签页与任务栏常用尺寸，48 给高分屏与 Windows 快捷方式
  { file: 'favicon.ico', shape: 'rounded', sizes: [16, 32, 48] },
  // iOS 添加到主屏幕用，方形满底、不透明（圆角由 iOS 遮罩）
  { file: 'apple-touch-icon.png', shape: 'square', sizes: [180] },
];

export const ICON_FILES: readonly string[] = [SVG_ICON_FILE, ...RASTER_ICONS.map((i) => i.file)];

/** 清单 JSON 的结构：source 是生成源的哈希，files 是各产物文件的 sha256 */
export interface IconManifest {
  note: string;
  source: string;
  files: Record<string, string>;
}

export const MANIFEST_NOTE =
  '由 pnpm icons（scripts/generate-icons.ts）生成，勿手改；scripts/icons.test.ts 据此检查产物';

export function sha256(data: string | Uint8Array): string {
  return createHash('sha256').update(data).digest('hex');
}

/**
 * 生成源的哈希：两种形状的 SVG 输出加上产物规格（文件、形状、尺寸）。
 * 改了图形、底色、布局或产物尺寸而没重新生成，这个哈希就与清单对不上。
 */
export function iconSourceHash(): string {
  return sha256(
    JSON.stringify({
      rounded: faviconSvg('rounded'),
      square: faviconSvg('square'),
      svgFile: SVG_ICON_FILE,
      raster: RASTER_ICONS,
    }),
  );
}

export function readManifest(): IconManifest {
  if (!existsSync(MANIFEST_PATH)) {
    throw new Error('缺少 scripts/icons.manifest.json：在 frontend/ 下运行 pnpm icons 生成图标与清单');
  }
  return JSON.parse(readFileSync(MANIFEST_PATH, 'utf8')) as IconManifest;
}
