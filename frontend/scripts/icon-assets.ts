// 站点图标产物清单：生成哪些文件、各自用哪种形状、格式与尺寸，以及记录源哈希与产物哈希的清单 JSON。
// 生成脚本 generate-icons.ts 与一致性测试 icons.test.ts 共用这里，两边对「源」和「产物」的口径一致。
import { createHash } from 'node:crypto';
import { existsSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';

import { faviconSvg, type FaviconShape } from '../src/lib/scales-glyph.ts';

const FRONTEND_DIR = fileURLToPath(new URL('..', import.meta.url));
const SCRIPTS_DIR = join(FRONTEND_DIR, 'scripts');
export const PUBLIC_DIR = join(FRONTEND_DIR, 'public');
export const MANIFEST_PATH = join(SCRIPTS_DIR, 'icons.manifest.json');

/**
 * 位图产物：由对应形状的 SVG 渲染。ico 把多个尺寸打包成一个文件；png 是单张图，只有一个尺寸。
 * 格式显式写出，不从文件扩展名推断。
 */
export type RasterIcon =
  | { file: string; format: 'ico'; shape: FaviconShape; sizes: readonly number[] }
  | { file: string; format: 'png'; shape: FaviconShape; size: number };

export const SVG_ICON_FILE = 'favicon.svg';

export const RASTER_ICONS: readonly RasterIcon[] = [
  // 旧浏览器与书签栏用 .ico；16/32 是标签页与任务栏常用尺寸，48 给高分屏与 Windows 快捷方式
  { file: 'favicon.ico', format: 'ico', shape: 'rounded', sizes: [16, 32, 48] },
  // iOS 添加到主屏幕用，方形满底、不透明（圆角由 iOS 遮罩）
  { file: 'apple-touch-icon.png', format: 'png', shape: 'square', size: 180 },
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

// 渲染与编码产物的脚本：它们的内容也算生成源（见 iconSourceHash）
const GENERATOR_FILES = ['generate-icons.ts', 'image-encode.ts'];

export function sha256(data: string | Uint8Array): string {
  return createHash('sha256').update(data).digest('hex');
}

/**
 * 生成源的哈希：两种形状的 SVG 输出、产物规格（文件、格式、形状、尺寸），以及渲染与编码脚本
 * generate-icons.ts、image-encode.ts 的全文。改了图形、底色、布局、尺寸、渲染参数或编码方式而没重新
 * 生成，这个哈希就与清单对不上。
 *
 * 脚本按全文计入是有意的：只改这两个脚本的注释或格式也会要求运行 pnpm icons。宁可多生成一次
 * （产物不变时只有清单的源哈希变），也不去判断哪些改动「不影响产物」而漏掉真影响的。
 * 换行统一成 LF 再算，Windows 上检出为 CRLF 不影响结果。
 */
export function iconSourceHash(): string {
  const generators = Object.fromEntries(
    GENERATOR_FILES.map((file) => [
      file,
      readFileSync(join(SCRIPTS_DIR, file), 'utf8').replace(/\r\n/g, '\n'),
    ]),
  );
  return sha256(
    JSON.stringify({
      rounded: faviconSvg('rounded'),
      square: faviconSvg('square'),
      svgFile: SVG_ICON_FILE,
      raster: RASTER_ICONS,
      generators,
    }),
  );
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

/**
 * 校验清单 JSON 的结构并返回清单：source 是字符串，files 恰好含全部产物文件名、值都是字符串。
 * 不对就抛中文错误并写明怎么修，免得测试只报「哈希不一致」或 undefined 访问错误、看不出真正原因。
 */
export function parseManifest(raw: unknown): IconManifest {
  const fail = (problem: string): never => {
    throw new Error(
      `scripts/icons.manifest.json 格式不对：${problem}，在 frontend/ 下运行 pnpm icons 重新生成`,
    );
  };
  if (!isRecord(raw)) return fail('顶层不是对象');
  if (typeof raw.source !== 'string') return fail('source 缺失或不是字符串');
  if (!isRecord(raw.files)) return fail('files 缺失或不是对象');
  const files: Record<string, string> = {};
  for (const file of ICON_FILES) {
    const hash = raw.files[file];
    if (hash === undefined) return fail(`缺少 files.${file}`);
    if (typeof hash !== 'string') return fail(`files.${file} 不是字符串`);
    files[file] = hash;
  }
  const extra = Object.keys(raw.files).filter((file) => !ICON_FILES.includes(file));
  if (extra.length > 0) return fail(`files 里多出 ${extra.join('、')}`);
  return { note: typeof raw.note === 'string' ? raw.note : '', source: raw.source, files };
}

export function readManifest(): IconManifest {
  if (!existsSync(MANIFEST_PATH)) {
    throw new Error('缺少 scripts/icons.manifest.json：在 frontend/ 下运行 pnpm icons 生成图标与清单');
  }
  let raw: unknown;
  try {
    raw = JSON.parse(readFileSync(MANIFEST_PATH, 'utf8'));
  } catch {
    throw new Error(
      'scripts/icons.manifest.json 不是合法的 JSON，在 frontend/ 下运行 pnpm icons 重新生成',
    );
  }
  return parseManifest(raw);
}
