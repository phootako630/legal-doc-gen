// 开通账号页的「数据存放说明」：律师勾选「已知晓」后才能开通。
// 上线前须由律师代表确认措辞（可与 #350 的正式声明一起定），改文字只改这里。
// 天数与存放地点须与实际部署一致：快照 180 天 = SNAPSHOT_RETENTION_DAYS，案件的天数取
// lib/guide-limits.ts 的 CASE_RETENTION_DAYS，登记表的天数取 lib/register.ts 的 REGISTER_RETENTION_DAYS；
// 管理员、被指派的律师能看到的几项见 docs/adr/0002；
// 部署地点与 OCR 见 deploy/README.md 开头「部署地点与合规」
import { CASE_RETENTION_DAYS } from './guide-limits';
import { REGISTER_RETENTION_DAYS } from './register';

export const DATA_NOTICE: string[] = [
  '您的手机号只用于登录和账号管理。',
  '您上传的案卷存放在香港的服务器上；扫描件会发送到新加坡做文字识别。',
  `案件保留 ${CASE_RETENTION_DAYS} 天后自动删除；用于检查识别质量的案件留底（上传的材料、识别结果和您最终确认的内容）保存 180 天后自动删除。`,
  `管理员打不开您的案件，但能在「起诉登记表」看到每个案件的合同编号、被告名称、项目（工程地点）、经办律师、开始时间和生成起诉状的时间，用来核对有没有漏做；这几项在起诉状生成 ${REGISTER_RETENTION_DAYS} 天后自动删除；没生成起诉状的，对上了登记的随那条登记保留到完成后 ${REGISTER_RETENTION_DAYS} 天，没对上的随案件删除。`,
  '管理员在「起诉登记表」把起诉要求分给某位律师后，那位律师能看到这条登记的被告名称、合同编号、收到日期、状态和开始、生成时间；案件由其他律师办理的，另注明「由其他律师办理」，看不到是谁。那位律师点「已收到」后，管理员能看到确认的时间；这条登记先后分给过谁、谁分的，也会记下来，只有管理员能看到，随登记一起删除。',
];
