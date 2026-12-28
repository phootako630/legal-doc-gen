// 使用说明的律师部分：做一个案件的步骤、四种状态怎么处理、下载前后要注意什么
import { FieldStatusBadge } from '@/components/review/FieldStatusBadge';
import { CASE_RETENTION_DAYS, LOGIN_LOCK_MINUTES, LOGIN_MAX_FAILURES } from '@/lib/guide-limits';
import type { FieldStatus } from '@/lib/types';
import { ACCEPTED_FORMATS_LABEL, MAX_TOTAL_MB } from '@/lib/upload-limits';
import { GuideList, GuideSection, GuideSteps, GuideTable } from './GuideSection';

const STATUSES: { status: FieldStatus; meaning: string; action: string }[] = [
  { status: 'normal', meaning: '系统没有发现问题', action: '仍请对照出处看一遍' },
  {
    status: 'ocr_uncertain',
    meaning: '扫描件识别、系统推算，或在原文里没找到',
    action: '对照材料原件确认，不对就改',
  },
  { status: 'conflict', meaning: '几份材料写得不一样', action: '比较各处来源，确定用哪个' },
  { status: 'missing', meaning: '材料里没有读到', action: '查看哪些页没读过，找到后填上' },
];

export function LawyerGuide() {
  return (
    <>
      <GuideSection title="做一个案件">
        <p>
          系统从案卷里读出信息、填好起诉状，由您核对后使用。
          <strong>标为「正常」不等于一定正确</strong>，主体、金额、日期请都看一遍。
        </p>
        <GuideSteps>
          <li>
            <strong>上传材料。</strong>审批表和合同必需，验收报告建议一起传，补充协议、战略 /
            框架合同有就传。支持 {ACCEPTED_FORMATS_LABEL}，合计不超过 {MAX_TOTAL_MB} MB。
          </li>
          <li>
            <strong>确认材料类型。</strong>认错的请改正；几份材料合成一个 PDF 的，点「拆分」。
          </li>
          <li>
            <strong>开始分析。</strong>通常要几分钟，不用在页面上等，结束时右下角会提醒。
          </li>
          <li>
            <strong>回答提问。</strong>
            材料对不上、验收台数定不下来、欠款含不含质保金等，系统会停下来问您。暂不确定可以留空，起诉状会写【待补充】。
          </li>
          <li>
            <strong>核对案件信息。</strong>
            点一栏，旁边会打开它在材料中的出处；点内容可以直接修改，自动保存。
          </li>
          <li>
            <strong>生成并下载。</strong>看过预览再下载
            Word。之后又改了内容，要重新生成、重新下载。
          </li>
        </GuideSteps>
      </GuideSection>

      <GuideSection title="四种状态怎么处理">
        <GuideTable
          head={['状态', '意思', '您要做的']}
          rows={STATUSES.map(({ status, meaning, action }) => ({
            key: status,
            cells: [<FieldStatusBadge status={status} />, meaning, action],
          }))}
        />
      </GuideSection>

      <GuideSection title="下载前后要注意">
        <GuideList>
          <li>
            <strong>「冲突」和「待核实」的提醒只在网页上有，Word 里没有</strong>
            ，请在下载前处理完。
          </li>
          <li>
            Word 里的黄色底色只表示由系统填入，定稿前请去掉；【待补充】要您手动填写。
          </li>
          <li>
            案件从发起起保留 {CASE_RETENTION_DAYS}{' '}
            天，到期不能再打开；期间换电脑也能从「我的案件」接着做。
          </li>
          <li>开始分析后才发现漏传材料的，要新建案件，重新上传全部材料。</li>
        </GuideList>
      </GuideSection>

      <GuideSection title="其他">
        <GuideList>
          <li>
            <strong>分给我的起诉要求：</strong>
            管理员分给您的会出现在「我的案件」，看到后请点「已收到」。分错了请直接告诉管理员。
          </li>
          <li>
            <strong>忘记密码：</strong>请管理员发重设链接。连续输错 {LOGIN_MAX_FAILURES} 次会锁定{' '}
            {LOGIN_LOCK_MINUTES} 分钟。
          </li>
          <li>
            <strong>发现问题：</strong>
            某一栏读错了，点那一栏的「识别有误」；其他问题点页面顶部的「意见反馈」，其中请勿填写当事人名称和金额。
          </li>
        </GuideList>
      </GuideSection>
    </>
  );
}
