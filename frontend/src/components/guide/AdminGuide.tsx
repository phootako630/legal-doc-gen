// 使用说明的管理员部分：账号管理、原告信息表、起诉登记表，以及为什么打不开别人的案件
import {
  BRANCH_TABLE_STALE_DAYS,
  CASE_RETENTION_DAYS,
  INVITE_LINK_DAYS,
  RESET_LINK_HOURS,
} from '@/lib/guide-limits';
import { OVERDUE_DAYS, REGISTER_RETENTION_DAYS, STATUS_LABEL } from '@/lib/register';
import { GuideList, GuideSection, GuideSteps, GuideTable } from './GuideSection';

const FOLLOW_UPS: { see: string; meaning: string; action: string }[] = [
  {
    see: '标红',
    meaning: `收到邮件超过 ${OVERDUE_DAYS} 天还没开始`,
    action: '还没指派的先指派；已指派的，联系该律师',
  },
  { see: '还没确认收到', meaning: '律师没有点「已收到」', action: '提醒律师登录查看' },
  {
    see: STATUS_LABEL.check,
    meaning: '系统不能确定某个案件是不是这一条',
    action: '对照后选「是同一件」或「不是同一件」；选「不是同一件」不能撤销',
  },
  {
    see: STATUS_LABEL.expired,
    meaning: `案件满 ${CASE_RETENTION_DAYS} 天已清除，没有生成起诉状`,
    action: '请律师重新上传材料',
  },
  {
    see: '未关联登记的案件',
    meaning: '已生成起诉状，但没匹配到登记：可能没登记过，也可能合同编号或收到日期对不上',
    action: '没登记过的点「补登记」，登记过的点「关联已有登记」',
  },
];

export function AdminGuide() {
  return (
    <>
      <GuideSection title="管理员能看到什么">
        <p>
          <strong>管理员打不开其他律师的案件</strong>
          ，这是为保守客户秘密特意设计的，不是故障；别人的案件只能在起诉登记表上看到进度。
        </p>
      </GuideSection>

      <GuideSection title="账号管理">
        <GuideList>
          <li>
            <strong>邀请律师：</strong>
            填姓名和手机号生成链接，用微信单独发给本人，对方自己设密码。已有账号的不要再邀请，换手机号请点「改资料」。
          </li>
          <li>
            <strong>律师忘记密码：</strong>在「⋯」里点「重设密码」，把链接发给本人。
          </li>
          <li>
            <strong>链接有效期：</strong>邀请 {INVITE_LINK_DAYS} 天，重设密码 {RESET_LINK_HOURS}{' '}
            小时，都只能用一次；找不到了就重新生成。
          </li>
          <li>
            <strong>律师离开：</strong>点「停用账号」，并把此人没完成的登记改派给别人。
          </li>
        </GuideList>
      </GuideSection>

      <GuideSection title="原告信息表">
        <p>
          起诉状里原告的信用代码、法定代表人 /
          负责人和住所地都从这张表自动填入，表里错了，新生成的起诉状就会跟着错。
        </p>
        <GuideSteps>
          <li>下载当前的 Excel，在上面修改。</li>
          <li>
            点「更新原告信息表（Excel）」上传，核对系统列出的变更，再点「确认更新」。
          </li>
          <li>更新错了，在「历史版本」里恢复。</li>
        </GuideSteps>
        <p>
          负责人变更后请及时更新；超过 {BRANCH_TABLE_STALE_DAYS} 天没更新，系统会提醒。
        </p>
      </GuideSection>

      <GuideSection title="起诉登记表">
        <p>
          用来防止漏做：收到要求起诉的邮件就登记一条，系统按合同编号自动标出谁在做、有没有生成起诉状。
        </p>
        <GuideSteps>
          <li>
            <strong>登记。</strong>
            点「新增登记」，粘贴附件文件名可自动填入合同编号和被告名称，核对后保存。附件多时用「批量登记」，一次选中多个附件；已经整理成表格的用「导入
            Excel」。
          </li>
          <li>
            <strong>指派律师。</strong>
            该律师会在「我的案件」里看到，但看不到备注。系统不发短信或邮件，急件请另外告知。
          </li>
          <li>
            <strong>跟进。</strong>按下表处理。
          </li>
        </GuideSteps>
        <GuideTable
          head={['看到什么', '说明', '您要做的']}
          rows={FOLLOW_UPS.map(({ see, meaning, action }) => ({
            key: see,
            cells: [see, meaning, action],
          }))}
        />
        <GuideList>
          <li>
            没用系统写的起诉状，系统不知道，请在「⋯」里标为「{STATUS_LABEL.external}
            」；不需要起诉的标为「{STATUS_LABEL.ignored}」。
          </li>
          <li>
            <strong>「{STATUS_LABEL.generated}」不代表已经起诉或立案。</strong>
          </li>
          <li>
            已生成起诉状或已手动标记的登记，从首次生成或标记那天算起（两个日期都有的，按较早的算），满{' '}
            {REGISTER_RETENTION_DAYS} 天后自动删除；需要长期保存的，请先导出。
          </li>
        </GuideList>
      </GuideSection>
    </>
  );
}
