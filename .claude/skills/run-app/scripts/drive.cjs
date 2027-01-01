// 用 Playwright 走完 上传 → 读取材料 → 核对 → 预览 四步，每步截图；同时保存分析结果与生成的诉状文本。
//
// 用法：node drive.cjs <输出目录> <文件1> [文件2 ...] [--resume]
//   --resume：遇到断点（「提交并继续」）时按页面默认值提交并继续；不加则截图后停止，交给人判断。
// 输出（输出目录下）：01-upload.png … 06-preview-full.png（02b-materials.png 为材料类型确认，05b-material-panel.png 为选中字段后的材料面板）、04-pending-N.png、
//   analyze.json（分析结束后取回的案件，或 /api/resume 的最后一次响应）、complaint.txt（/api/generate 生成的全文）。
// 文件名会影响材料类型识别：建议含「审批表」「合同」「检验报告 / 验收报告」等字样。
const fs = require('fs');
const path = require('path');

const PLAYWRIGHT = process.env.PLAYWRIGHT_MODULE || '/opt/node22/lib/node_modules/playwright';
const { chromium } = require(PLAYWRIGHT);

const args = process.argv.slice(2);
const resume = args.includes('--resume');
const [outDir, ...files] = args.filter((a) => a !== '--resume');
if (!outDir || files.length === 0) {
  console.error('用法：node drive.cjs <输出目录> <文件1> [文件2 ...] [--resume]');
  process.exit(2);
}
fs.mkdirSync(outDir, { recursive: true });

const MIME = {
  '.pdf': 'application/pdf',
  '.docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
};
const URL = process.env.APP_URL || 'http://localhost:5173';
const ANALYSIS_TIMEOUT_MS = 15 * 60 * 1000;

(async () => {
  const browser = await chromium.launch({ args: ['--no-sandbox'] });
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 }, locale: 'zh-CN' });
  page.on('pageerror', (e) => console.log('页面报错', e.message));
  page.on('response', async (res) => {
    const u = res.url();
    try {
      const body = /\/api\/(analyze\/start|resume|case\/[^/]+)$/.test(u) ? await res.text() : '';
      if (body) {
        if (!/\/analyze\/start$/.test(u)) fs.writeFileSync(path.join(outDir, 'analyze.json'), body);
        if (res.status() >= 400) console.log('分析接口返回', res.status(), body.slice(0, 300));
      } else if (/\/api\/generate$/.test(u) && res.ok()) {
        const body = await res.json();
        // 去掉填空标记 ⟦⟧，便于与律师诉状逐句对比
        fs.writeFileSync(path.join(outDir, 'complaint.txt'), body.complaint_text.replace(/[⟦⟧]/g, ''));
      }
    } catch {
      // 响应体读取失败不影响页面流程
    }
  });
  const shot = (name, full = true) =>
    page.screenshot({ path: path.join(outDir, `${name}.png`), fullPage: full });

  await page.goto(URL);
  await page.waitForTimeout(1500);
  await shot('01-upload');

  // 必须用 buffer + 显式 mimeType：只给路径时 File.type 可能为空，前端会以「格式不支持」拒收
  await page.locator('input[type=file]').first().setInputFiles(
    files.map((f) => ({
      name: path.basename(f),
      mimeType: MIME[path.extname(f).toLowerCase()] || 'application/octet-stream',
      buffer: fs.readFileSync(f),
    })),
  );
  await page.waitForTimeout(1500);
  await shot('02-selected');
  // 上传识别后停在「材料确认」：截图看每份文件的识别类型，再确认开始分析
  await page.getByRole('button', { name: '上传并识别' }).click();
  await page.getByText('请确认每份材料的类型').waitFor({ timeout: 300000 });
  await shot('02b-materials');
  await page.getByRole('button', { name: /开始分析|仍然分析/ }).click();
  await page.waitForTimeout(15000);
  await shot('03-processing');

  const t0 = Date.now();
  let pauses = 0;
  for (;;) {
    if (await page.getByRole('button', { name: /确认并生成起诉状/ }).count()) break;
    if (await page.getByRole('button', { name: '提交并继续' }).count()) {
      pauses += 1;
      await shot(`04-pending-${pauses}`);
      console.log(`第 ${pauses} 次断点（截图 04-pending-${pauses}.png）`);
      if (!resume) {
        console.log('未加 --resume，停在断点处');
        await browser.close();
        return;
      }
      // 问本案是哪份合同的，页面不预选，不选交不了
      const unsure = page.getByRole('radio', { name: '不确定' });
      if (await unsure.count()) await unsure.click();
      await page.getByRole('button', { name: '提交并继续' }).click();
      await page.waitForTimeout(5000);
      continue;
    }
    if (await page.getByText('这个案件没有分析完').count()) {
      await shot('failed');
      console.log('分析失败，见 failed.png 与 analyze.json 的 failure');
      await browser.close();
      process.exit(1);
    }
    if (Date.now() - t0 > ANALYSIS_TIMEOUT_MS) {
      await shot('timeout');
      console.log('等待分析超时（15 分钟），见 timeout.png 与后端日志');
      await browser.close();
      process.exit(1);
    }
    await page.waitForTimeout(3000);
  }
  console.log(`分析用时 ${Math.round((Date.now() - t0) / 1000)} 秒，断点 ${pauses} 次`);

  await page.waitForTimeout(1000);
  await shot('05-review-top', false);
  await shot('05-review-full');
  // 选中第一个带页码的字段（点字段名那一格，不点值、免得进入编辑），截右侧材料面板（审核工作区，#246）
  const located = page.locator('tr[aria-selected]').filter({ hasText: /材料第 \d+ 页/ }).first();
  if (await located.count()) {
    await located.scrollIntoViewIfNeeded();
    await located.locator('td').first().click();
    await page.waitForSelector('[role=tabpanel] canvas, [role=tabpanel] mark', { timeout: 30000 }).catch(() => undefined);
    await page.waitForTimeout(800);
    await shot('05b-material-panel', false);
  }
  await page.getByRole('button', { name: /确认并生成起诉状/ }).click();
  await page.waitForSelector('text=下载', { timeout: 120000 });
  await page.waitForTimeout(1500);
  await shot('06-preview-top', false);
  await shot('06-preview-full');
  await browser.close();
  console.log('完成，输出在', outDir);
})().catch((e) => {
  console.error(e);
  process.exit(1);
});
