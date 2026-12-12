"use client";
import Link from "next/link";
import { useEffect, useState, type ReactNode } from "react";
import { Icon, type IconName } from "@/components/ds/icons";
import { Card, focusRing } from "@/components/ds/primitives";
import { SegmentedControl } from "@/components/ds/controls";
import { setTheme, useTheme, type Theme } from "@/components/ds/theme";
import { getPublisherStatus, listDestinations, type Destination, type PublisherStatus } from "@/lib/library";
import { cn } from "@/lib/utils";
import { loaders, useLoad } from "../library/views";

const link = cn("text-accent-text underline-offset-[3px] hover:underline", focusRing);
const Section = ({ icon, title, children }: { icon: IconName; title: string; children: ReactNode }) => (
  <Card as="section" className="flex flex-col gap-3 p-5"><h2 className="flex items-center gap-2 text-cardt"><Icon name={icon} size={16} className="text-muted" />{title}</h2>{children}</Card>
);

type State = "ok" | "fix" | "unknown";
const MARK: Record<State, [IconName, string]> = { ok: ["check", "text-good"], fix: ["warning", "text-warn"], unknown: ["alerts", "text-muted"] };

export default function SettingsPage() {
  const theme = useTheme();
  const [dests, setDests] = useState<Destination[] | null>(null);
  const [pub, setPub] = useState<PublisherStatus | null>(null);
  const cs = useLoad(loaders.cs);
  useEffect(() => {
    listDestinations().then(setDests).catch(() => setDests([]));
    getPublisherStatus().then(setPub).catch(() => {});
  }, []);

  const meta = (dests ?? []).filter((d) => d.platform !== "youtube");
  const metaOn = meta.filter((d) => d.ig_username).length;
  const csState: State = cs.error ? "fix" : !cs.data ? "unknown" : cs.data.available ? "ok" : "fix";
  const services: { name: string; state: State; text: string; to: string; cta: string }[] = [
    { name: "Google sign-in (YouTube)", state: !pub ? "unknown" : pub.client_configured ? "ok" : "fix", text: !pub ? "Checking" : pub.client_configured ? "Set up on this Mac" : "Not set up, so YouTube accounts can't be connected", to: "/channels", cta: "Channels" },
    { name: "Meta tokens (Instagram, Threads)", state: !dests ? "unknown" : metaOn === meta.length ? "ok" : "fix", text: !dests ? "Checking" : `${metaOn} of ${meta.length} accounts have a token saved. Whether Meta still accepts it isn't checked.`, to: "/channels", cta: "Channels" },
    { name: "Creative Studio", state: csState, text: cs.error ? "Can't ask the server" : !cs.data ? "Checking" : cs.data.available ? "Reachable: templates and styles load" : cs.data.reason, to: "/library?tab=templates", cta: "Templates" },
  ];

  return (
    <div className="m-page grid max-w-3xl gap-4">
      <Section icon="settings" title="Appearance">
        <p className="text-body text-muted">Auto follows your system. The choice is kept in this browser.</p>
        <SegmentedControl label="Theme" value={theme} onChange={(t: Theme) => setTheme(t)} options={[{ id: "dark", label: "Dark" }, { id: "light", label: "Light" }, { id: "auto", label: "Auto" }]} />
      </Section>
      <Section icon="channels" title="Connected services">
        <ul className="flex flex-col divide-y divide-line">
          {services.map((s) => (
            <li key={s.name} className="flex items-start gap-3 py-2.5 first:pt-0 last:pb-0">
              <Icon name={MARK[s.state][0]} size={16} className={cn("mt-0.5 flex-none", MARK[s.state][1])} />
              <div className="min-w-0 flex-1"><p className="font-semibold">{s.name}</p><p className="text-body text-muted">{s.text}</p></div>
              <Link href={s.to} className={cn(link, "text-body")}>{s.cta}</Link>
            </li>
          ))}
        </ul>
      </Section>
      <Section icon="alerts" title="About this Mac">
        <p className="text-body text-muted">Content Garden runs on this Mac. It must be awake for posts to go out at their slot and for drafts to arrive. Nothing publishes until you approve it.</p>
      </Section>
      <p className="text-meta text-muted">AI provider, Whisper size and default caption style belonged to the clip projects. They are still saved and editable on the <Link href="/legacy/settings" className={link}>previous Settings page</Link>.</p>
    </div>
  );
}
