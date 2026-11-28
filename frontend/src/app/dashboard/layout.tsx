// Doubloon's section: the tabs stay mounted while the pages under them change (template.tsx fades them in).
// Before the company registered, the section shows the registration invitation instead.
import { DoubloonGate } from "@/components/DoubloonGate";
import { DoubloonTabs } from "@/components/shells";

export default function DoubloonLayout({ children }: { children: React.ReactNode }) {
  return (
    <DoubloonGate>
      <div className="space-y-6">
        <DoubloonTabs />
        {children}
      </div>
    </DoubloonGate>
  );
}
