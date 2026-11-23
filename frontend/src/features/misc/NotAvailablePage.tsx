import { Construction } from "lucide-react";
import { Link } from "react-router-dom";
import { Page } from "@/components/layout/AppShell";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/feedback";

export function NotAvailablePage({ title, description }: { title: string; description: string }) {
  return (
    <Page>
      <Card className="mx-auto max-w-xl">
        <EmptyState icon={<Construction />} title={title} description={description}
          action={<Button asChild size="sm"><Link to="/dashboard">Back to dashboard</Link></Button>} />
      </Card>
    </Page>
  );
}
