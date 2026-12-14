// 功能开关（#246）：登录后向后端读一次 GET /api/features；读到之前、读不到时一律按关闭（审核页与旧版一致）。
import { useEffect, useState } from 'react';
import { FEATURES_OFF, loadFeatures, type Features } from '@/lib/features';

/** ready：已登录（或后端未开启登录）后才读，登录页不发请求 */
export function useFeatures(ready: boolean): Features {
  const [features, setFeatures] = useState<Features>(FEATURES_OFF);
  useEffect(() => {
    if (!ready) return;
    let cancelled = false;
    void loadFeatures().then((f) => {
      if (!cancelled) setFeatures(f);
    });
    return () => {
      cancelled = true;
    };
  }, [ready]);
  return features;
}
