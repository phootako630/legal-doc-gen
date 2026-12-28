// 「使用说明」页：律师只看律师部分；管理员多一个标签，看管理员部分
import { Card, CardContent } from '@/components/ui/card';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { AdminGuide } from './AdminGuide';
import { LawyerGuide } from './LawyerGuide';

function GuideCard({ children }: { children: React.ReactNode }) {
  return (
    <Card className="py-0 shadow-sm">
      <CardContent className="divide-y divide-border px-0">{children}</CardContent>
    </Card>
  );
}

export function GuidePage({ isAdmin }: { isAdmin: boolean }) {
  const lawyer = (
    <GuideCard>
      <LawyerGuide />
    </GuideCard>
  );
  if (!isAdmin) return lawyer;
  return (
    <Tabs defaultValue="lawyer" className="gap-4">
      <TabsList>
        <TabsTrigger value="lawyer">做案件</TabsTrigger>
        <TabsTrigger value="admin">管理员</TabsTrigger>
      </TabsList>
      <TabsContent value="lawyer">{lawyer}</TabsContent>
      <TabsContent value="admin">
        <GuideCard>
          <AdminGuide />
        </GuideCard>
      </TabsContent>
    </Tabs>
  );
}
