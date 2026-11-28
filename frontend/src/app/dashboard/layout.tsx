// Doubloon's section: the tabs stay mounted while the pages under them change (template.tsx fades them in).
import { DoubloonTabs } from "@/components/shells";

export default function DoubloonLayout({ children }: { children: React.ReactNode }) {
  return (
    <div className="space-y-6">
      <DoubloonTabs />
      {children}
    </div>
  );
}
