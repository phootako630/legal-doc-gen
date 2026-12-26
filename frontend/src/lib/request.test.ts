// 页面请求共用的报错文字：操作和随后的重新读取都失败时怎么写
import { describe, expect, it } from 'vitest';
import { joinReasons } from './request';

describe('操作失败后重新读取也失败', () => {
  it('两个原因各占一行', () => {
    expect(joinReasons('没有删除', '读取失败')).toBe('没有删除\n读取失败');
  });

  it('操作成功、只是读取失败时只写读取的原因', () => {
    expect(joinReasons(null, '读取失败')).toBe('读取失败');
  });

  it('原因相同（如断网）只写一次', () => {
    expect(joinReasons('网络连接失败', '网络连接失败')).toBe('网络连接失败');
  });
});
