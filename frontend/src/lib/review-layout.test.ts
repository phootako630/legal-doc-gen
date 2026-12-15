// 审核工作区布局（#257）：按网页可用宽度（CSS px）分三档、分隔条拖动的宽度计算与浏览器本地保存
import { describe, expect, it } from 'vitest';
import {
  SIDEBAR_WIDTH_KEY,
  clampSidebarWidth,
  defaultSidebarWidth,
  dragSidebarWidth,
  layoutTier,
  loadSidebarWidth,
  nudgeSidebarWidth,
  saveSidebarWidth,
} from './review-layout';

function memoryStorage(init: Record<string, string> = {}) {
  const data = { ...init };
  return {
    data,
    getItem: (k: string) => (k in data ? data[k] : null),
    setItem: (k: string, v: string) => {
      data[k] = v;
    },
  };
}

describe('layoutTier', () => {
  it('≥1600 并排；1280–1599 并排且导航收起；<1280 材料面板改抽屉', () => {
    expect(layoutTier(1920)).toBe('wide');
    expect(layoutTier(1600)).toBe('wide');
    expect(layoutTier(1599)).toBe('compact');
    expect(layoutTier(1440)).toBe('compact');
    expect(layoutTier(1280)).toBe('compact');
    expect(layoutTier(1279)).toBe('drawer');
    expect(layoutTier(1024)).toBe('drawer');
  });
});

describe('clampSidebarWidth', () => {
  it('不小于材料面板最小宽度，也不把字段表挤到最小宽度以下', () => {
    expect(clampSidebarWidth(200, 1500)).toBe(360);
    expect(clampSidebarWidth(500, 1500)).toBe(500);
    // 容器 1176：字段表至少留 560，分隔条 12 → 材料面板最多 604
    expect(clampSidebarWidth(900, 1176)).toBe(604);
  });

  it('容器太窄时材料面板守住最小宽度', () => {
    expect(clampSidebarWidth(500, 800)).toBe(360);
  });

  it('非数字退回最小宽度', () => {
    expect(clampSidebarWidth(Number.NaN, 1500)).toBe(360);
  });
});

describe('defaultSidebarWidth', () => {
  it('宽屏 640，笔记本 480', () => {
    expect(defaultSidebarWidth('wide')).toBe(640);
    expect(defaultSidebarWidth('compact')).toBe(480);
  });
});

describe('dragSidebarWidth / nudgeSidebarWidth', () => {
  it('分隔条往左拖材料面板变宽，往右拖变窄', () => {
    expect(dragSidebarWidth(500, 1000, 900)).toBe(600);
    expect(dragSidebarWidth(500, 1000, 1050)).toBe(450);
  });

  it('键盘左右方向键每次调整 16px，其他键不变', () => {
    expect(nudgeSidebarWidth(500, 'ArrowLeft')).toBe(516);
    expect(nudgeSidebarWidth(500, 'ArrowRight')).toBe(484);
    expect(nudgeSidebarWidth(500, 'ArrowUp')).toBeNull();
  });
});

describe('loadSidebarWidth / saveSidebarWidth', () => {
  it('保存后下次读出同一宽度（取整）', () => {
    const s = memoryStorage();
    saveSidebarWidth(s, 523.6);
    expect(s.data[SIDEBAR_WIDTH_KEY]).toBe('524');
    expect(loadSidebarWidth(s)).toBe(524);
  });

  it('没存过、存的不是正数 → null（用默认宽度）', () => {
    expect(loadSidebarWidth(memoryStorage())).toBeNull();
    expect(loadSidebarWidth(memoryStorage({ [SIDEBAR_WIDTH_KEY]: 'abc' }))).toBeNull();
    expect(loadSidebarWidth(memoryStorage({ [SIDEBAR_WIDTH_KEY]: '-5' }))).toBeNull();
    expect(loadSidebarWidth(null)).toBeNull();
  });

  it('浏览器禁用本地存储（读写抛错）时不影响页面', () => {
    const broken = {
      getItem: () => {
        throw new Error('SecurityError');
      },
      setItem: () => {
        throw new Error('QuotaExceededError');
      },
    };
    expect(loadSidebarWidth(broken)).toBeNull();
    expect(() => saveSidebarWidth(broken, 500)).not.toThrow();
  });
});
