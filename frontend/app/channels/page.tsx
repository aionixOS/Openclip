"use client";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { BRANDS, BrandDot, Icon, PlatformIcon, type BrandId } from "@/components/ds/icons";
import { Button, Card, Switch, focusRing } from "@/components/ds/primitives";
import { Dialog, EmptyState, Skeleton, useToast } from "@/components/ds/feedback";
import { useShellData } from "@/components/shell/data";
import { BRAND_DESTINATIONS, inScope } from "@/lib/brands";
import { connectInstagram, connectUrl, createDestination, deleteDestination, disconnectDestination, disconnectInstagram, getPublisherStatus, listDestinations, updateDestination, type Destination, type PublisherStatus } from "@/lib/library";
import { setDestinationOriginals } from "@/lib/originals";
import { brandOf } from "@/lib/posts";
import { cn } from "@/lib/utils";
import { loaders, useLoad } from "../library/views";

type Dlg = { kind: "edit" | "token" | "disconnect" | "remove"; d: Destination } | { kind: "add" } | null;
const meta = (d: Destination) => d.platform !== "youtube"; // Instagram and Threads share Meta's pasted-token flow
const handle = (d: Destination) => (d.ig_username ? `@${d.ig_username}` : d.yt_channel_title || d.name);
const link = cn("text-accent-text underline-offset-[3px] hover:underline", focusRing);
const field = cn("h-10 w-full rounded-btn border border-line bg-card px-3 text-body text-ink placeholder:text-muted", focusRing);
const msg = (e: unknown) => (e instanceof Error ? e.message : "Something went wrong");

export default function ChannelsPage() {
  const { scope } = useShellData();
  const toast = useToast();
  const [dests, setDests] = useState<Destination[] | null>(null);
  const [pub, setPub] = useState<PublisherStatus | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [dlg, setDlg] = useState<Dlg>(null);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const accounts = useLoad(loaders.accounts);
  // dialog fields
  const [f, setF] = useState({ name: "", platform: "youtube", slots: "", timezone: "", monetised: true, token: "", igId: "" });

  const load = useCallback(() => {
    listDestinations().then((d) => { setDests(d); setErr(null); }).catch((e: Error) => setErr(msg(e)));
    getPublisherStatus().then(setPub).catch(() => {});
  }, []);
  useEffect(load, [load]);

  const open = (next: Dlg) => {
    setProblem(null);
    if (next && next.kind !== "add") setF((x) => ({ ...x, slots: next.d.slots, timezone: next.d.timezone, monetised: !!next.d.monetised, token: "", igId: "" }));
    if (next?.kind === "add") setF((x) => ({ ...x, name: "", platform: "youtube" }));
    setDlg(next);
  };
  const act = async (work: () => Promise<unknown>, done: string) => {
    setBusy(true); setProblem(null);
    try { await work(); setDlg(null); toast(done); load(); } catch (e) { setProblem(msg(e)); }
    setBusy(false);
  };

  if (dests === null && !err) return <div className="flex flex-col gap-4"><Skeleton className="h-8 w-1/2" /><div className="grid gap-3 md:grid-cols-2 lg:grid-cols-3">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-32 w-full" />)}</div></div>;
  if (dests === null) return <EmptyState icon="warning" title="Can't load your accounts" action={<Button onClick={load}>Try again</Button>}>{err}</EmptyState>;

  const conn = (d: Destination) => (meta(d) ? !!d.ig_username : !!pub?.destinations.find((x) => x.id === d.id)?.connected);
  const mine = dests.filter((d) => inScope(scope, d.id));
  const groups: { id: BrandId | "other"; name: string; list: Destination[] }[] = [
    ...BRANDS.map((b) => ({ id: b.id, name: b.name, list: mine.filter((d) => BRAND_DESTINATIONS[b.id].includes(d.id)) })),
    { id: "other" as const, name: "Other accounts", list: mine.filter((d) => !brandOf(d.id)) },
  ].filter((g) => g.list.length);
  const connected = mine.filter(conn).length;
  const unified = (d: Destination) => accounts.data?.find((a) => a.id === d.id)?.unified_login;

  const d = dlg && dlg.kind !== "add" ? dlg.d : null;
  const footer = (go: ReactNodeLike, label: string, tone: "primary" | "secondary" = "primary") => (
    <>
      <Button onClick={() => setDlg(null)} disabled={busy}>Cancel</Button>
      <Button variant={tone} disabled={busy} onClick={go}>{label}</Button>
    </>
  );
  const alert = problem && <p role="alert" className="rounded-btn border border-crit bg-card p-2.5 text-body text-ink">{problem}</p>;

  return (
    <div className="m-page flex flex-col gap-6">
      {err && <p role="alert" className="rounded-btn border border-line2 bg-card p-3 text-body text-muted">Can&rsquo;t reach the server, so this may be out of date. <button type="button" onClick={load} className={cn(link, "underline")}>Try again</button></p>}
      <div className="flex flex-wrap items-center gap-3">
        <p className="flex-1 text-body text-muted">{connected} of {mine.length} accounts connected{pub && !pub.client_configured ? " · YouTube sign-in isn't set up on this Mac" : ""}</p>
        <Button icon="create" onClick={() => open({ kind: "add" })}>Connect an account</Button>
      </div>
      {mine.length === 0 && <EmptyState icon="channels" title="No accounts yet" action={<Button variant="primary" onClick={() => open({ kind: "add" })}>Connect an account</Button>}>Add a YouTube, Instagram or Threads account to start posting.</EmptyState>}
      {groups.map((g) => (
        <section key={g.id} aria-label={g.name} className="flex flex-col gap-2.5">
          <h2 className="text-body font-semibold">{g.id === "other" ? g.name : <BrandDot brand={g.id} />}</h2>
          <div className="m-stg grid gap-3 sm:grid-cols-[repeat(auto-fill,minmax(320px,1fr))]">
            {g.list.map((a) => {
              const ok = conn(a), exp = pub?.destinations.find((x) => x.id === a.id)?.yt_refresh_expires_at;
              return (
                <Card key={a.id} as="article" className="flex flex-col gap-3 p-4">
                  <div className="flex items-center gap-3">
                    <span className="flex h-10 w-10 flex-none items-center justify-center rounded-card bg-panel2"><PlatformIcon platform={a.platform} size={18} /></span>
                    <div className="min-w-0 flex-1"><h3 className="truncate font-semibold">{handle(a)}</h3><p className="text-meta text-muted">{a.platform} · {a.slots.split(",").join(" · ")}{unified(a) ? " · Unified login" : ""}</p></div>
                    <span className="inline-flex flex-none items-center gap-1.5 rounded-full bg-panel2 px-2.5 py-1 text-meta text-ink"><Icon name={ok ? "check" : "warning"} size={13} className={ok ? "text-good" : "text-warn"} />{ok ? (meta(a) ? "Token saved" : "Connected") : "Not connected"}</span>
                  </div>
                  {exp && <p className="text-meta text-ink">Sign-in expires {exp}. The Google app is in Testing: publish it, then reconnect.</p>}
                  <div className="flex flex-wrap items-center gap-2">
                    {ok ? <Button className="min-h-8 px-3 text-meta" onClick={() => open({ kind: "disconnect", d: a })}>Disconnect</Button>
                      : meta(a) ? <Button variant="primary" className="min-h-8 px-3 text-meta" onClick={() => open({ kind: "token", d: a })}>Connect with a token</Button>
                        : pub?.client_configured ? <a href={connectUrl(a.id)} className={cn("m-press inline-flex min-h-8 items-center rounded-btn bg-accent px-3 text-meta font-semibold text-on-accent hover:brightness-110", focusRing)}>Connect<span className="sr-only"> {a.name} with Google</span></a>
                          : <span className="text-meta text-muted">Google sign-in isn&rsquo;t set up yet</span>}
                    <Button variant="link" className="min-h-8 text-meta" onClick={() => open({ kind: "edit", d: a })}>Edit<span className="sr-only"> {a.name}</span></Button>
                  </div>
                </Card>
              );
            })}
          </div>
        </section>
      ))}
      <p className="text-meta text-muted">Which accounts take posts, and their modes, are in <Link href="/automations" className={link}>Automations</Link>. Source channels and their usage rights are still on the <Link href="/legacy/channels?tab=source" className={link}>older Channels page</Link>.</p>

      <Dialog open={dlg?.kind === "add"} onClose={() => setDlg(null)} title="Connect an account" footer={footer(() => act(() => createDestination(f.name.trim(), "", "12:00,18:00", f.platform as Destination["platform"]), "Account added. Now connect it."), "Add account")}>
        <div className="flex flex-col gap-3">
          <label className="flex flex-col gap-1 text-meta">Name<input className={field} value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} placeholder="e.g. Golden Geeks" /></label>
          <label className="flex flex-col gap-1 text-meta">Platform<select className={field} value={f.platform} onChange={(e) => setF({ ...f, platform: e.target.value })}><option value="youtube">YouTube</option><option value="instagram">Instagram</option><option value="threads">Threads</option></select></label>
          <p>You add the account here, then connect it with Google sign-in or a Meta token.</p>{alert}
        </div>
      </Dialog>
      <Dialog open={dlg?.kind === "edit"} onClose={() => setDlg(null)} title={d ? `Edit ${d.name}` : "Edit"} footer={footer(() => d && act(async () => {
        if (f.slots.trim() !== d.slots || f.timezone.trim() !== d.timezone) await updateDestination({ ...d, slots: f.slots.trim(), timezone: f.timezone.trim() });
        if (f.monetised !== !!d.monetised) await setDestinationOriginals(d.id, !!d.allow_original, f.monetised);
      }, "Saved"), "Save")}>
        <div className="flex flex-col gap-3">
          <label className="flex flex-col gap-1 text-meta">Posting times (24 h, comma separated)<input className={cn(field, "font-mono")} value={f.slots} onChange={(e) => setF({ ...f, slots: e.target.value })} placeholder="12:00,18:00" /></label>
          <label className="flex flex-col gap-1 text-meta">Time zone<input className={cn(field, "font-mono")} value={f.timezone} onChange={(e) => setF({ ...f, timezone: e.target.value })} placeholder="Asia/Kolkata" /></label>
          <div className="flex items-center gap-3"><Switch checked={f.monetised} onChange={(v) => setF({ ...f, monetised: v })} label="This account is monetised" /><span>Monetised: posts not cleared for commercial use are refused.</span></div>
          {alert}
          <Button variant="link" className="self-start text-crit" onClick={() => d && open({ kind: "remove", d })}>Remove this account…</Button>
        </div>
      </Dialog>
      <Dialog open={dlg?.kind === "token"} onClose={() => setDlg(null)} title={d ? `Connect ${d.name}` : "Connect"} footer={footer(() => d && act(() => connectInstagram(d.id, f.token.trim(), f.igId.trim() || undefined).then(() => setF((x) => ({ ...x, token: "" }))), "Connected"), "Connect")}>
        <div className="flex flex-col gap-3">
          <label className="flex flex-col gap-1 text-meta">{d?.platform === "threads" ? "Threads" : "Instagram"} access token<input className={field} type="password" autoComplete="off" value={f.token} onChange={(e) => setF({ ...f, token: e.target.value })} /></label>
          {d?.platform !== "threads" && <label className="flex flex-col gap-1 text-meta">Account ID (only for Unified login)<input className={field} inputMode="numeric" pattern="\d+" autoComplete="off" value={f.igId} onChange={(e) => setF({ ...f, igId: e.target.value })} /></label>}
          <p>Paste the token from Meta&rsquo;s App Dashboard. It is sent once to this Mac and never shown again.</p>{alert}
        </div>
      </Dialog>
      <Dialog open={dlg?.kind === "disconnect"} onClose={() => setDlg(null)} title={d ? `Disconnect ${d.name}?` : "Disconnect"} footer={footer(() => d && act(() => (meta(d) ? disconnectInstagram(d.id) : disconnectDestination(d.id)), "Disconnected"), "Disconnect", "secondary")}>
        <div className="flex flex-col gap-3"><p>Posts already approved for this account will fail until you connect it again.</p>{alert}</div>
      </Dialog>
      <Dialog open={dlg?.kind === "remove"} onClose={() => setDlg(null)} title={d ? `Remove ${d.name}?` : "Remove"} footer={footer(() => d && act(() => deleteDestination(d.id), "Account removed"), "Remove account", "secondary")}>
        <div className="flex flex-col gap-3"><p>This removes the account and its posting slots, and can&rsquo;t be undone. An account that has already published something can&rsquo;t be removed.</p>{alert}</div>
      </Dialog>
    </div>
  );
}
type ReactNodeLike = () => unknown;
