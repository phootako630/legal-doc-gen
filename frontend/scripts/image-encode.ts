// 图标位图编码：把渲染得到的 RGBA 像素编码成 PNG，再把多个 PNG 打包成 ICO（PNG 内嵌格式）。
// 用 Node 自带 zlib 自己编码，不引入图像库；同样的像素总是编出同样的字节，重新生成不会无故改动产物。
import { Buffer } from 'node:buffer';
import { crc32, deflateSync } from 'node:zlib';

const PNG_SIGNATURE = Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);

function pngChunk(type: string, data: Buffer): Buffer {
  const length = Buffer.alloc(4);
  length.writeUInt32BE(data.length);
  const body = Buffer.concat([Buffer.from(type, 'ascii'), data]);
  const crc = Buffer.alloc(4);
  crc.writeUInt32BE(crc32(body));
  return Buffer.concat([length, body, crc]);
}

/**
 * 编码 8 位真彩 PNG。rgba 为逐行 RGBA 像素；alpha=false 时丢掉透明通道写成 RGB，
 * 此时像素必须全部不透明（否则丢通道会改变外观），不满足直接报错。
 */
export function encodePng(rgba: Uint8Array, size: number, alpha: boolean): Buffer {
  if (rgba.length !== size * size * 4) {
    throw new Error(`像素数据长度 ${rgba.length} 与 ${size}×${size} RGBA 不符`);
  }
  const channels = alpha ? 4 : 3;
  const raw = Buffer.alloc(size * (size * channels + 1));
  let out = 0;
  for (let y = 0; y < size; y++) {
    raw[out++] = 0; // 每行的过滤类型：不过滤
    for (let x = 0; x < size; x++) {
      const p = (y * size + x) * 4;
      if (!alpha && rgba[p + 3] !== 255) {
        throw new Error(`第 ${y + 1} 行第 ${x + 1} 列像素不是完全不透明，不能写成无透明通道的 PNG`);
      }
      for (let c = 0; c < channels; c++) raw[out++] = rgba[p + c];
    }
  }
  const ihdr = Buffer.alloc(13);
  ihdr.writeUInt32BE(size, 0);
  ihdr.writeUInt32BE(size, 4);
  ihdr[8] = 8; // 每通道 8 位
  ihdr[9] = alpha ? 6 : 2; // 6 = RGBA，2 = RGB
  // 10–12：压缩、过滤、隔行方式均为 0
  return Buffer.concat([
    PNG_SIGNATURE,
    pngChunk('IHDR', ihdr),
    pngChunk('IDAT', deflateSync(raw, { level: 9 })),
    pngChunk('IEND', Buffer.alloc(0)),
  ]);
}

/** 把若干正方形 PNG 打包成 ICO：6 字节文件头 + 每图 16 字节目录项 + 各 PNG 原样拼接 */
export function encodeIco(images: readonly { size: number; png: Buffer }[]): Buffer {
  const header = Buffer.alloc(6);
  header.writeUInt16LE(0, 0); // 保留
  header.writeUInt16LE(1, 2); // 类型 1 = 图标
  header.writeUInt16LE(images.length, 4);
  let offset = header.length + 16 * images.length;
  const entries = images.map(({ size, png }) => {
    if (size < 1 || size > 256) throw new Error(`ICO 不支持 ${size}×${size} 的图`);
    const entry = Buffer.alloc(16);
    entry[0] = size === 256 ? 0 : size; // 宽，0 表示 256
    entry[1] = size === 256 ? 0 : size; // 高
    entry[2] = 0; // 调色板颜色数：真彩无调色板
    entry[3] = 0; // 保留
    entry.writeUInt16LE(1, 4); // 色彩平面数
    entry.writeUInt16LE(32, 6); // 每像素位数
    entry.writeUInt32LE(png.length, 8);
    entry.writeUInt32LE(offset, 12);
    offset += png.length;
    return entry;
  });
  return Buffer.concat([header, ...entries, ...images.map((i) => i.png)]);
}
