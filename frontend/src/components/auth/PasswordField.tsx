// 带标签的密码输入框：修改密码弹窗使用
import { FormField } from '@/components/layout/FormField';
import { Input } from '@/components/ui/input';

export function PasswordField({
  label,
  value,
  onChange,
  autoComplete,
}: {
  label: string;
  value: string;
  onChange: (v: string) => void;
  autoComplete: string;
}) {
  return (
    <FormField label={label}>
      <Input
        type="password"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        autoComplete={autoComplete}
        className="h-9"
      />
    </FormField>
  );
}
