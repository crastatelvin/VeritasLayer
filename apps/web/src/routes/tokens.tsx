import { AlertTriangle, CircleCheck, CircleX, Clock, Info } from "lucide-react";
import type { ReactNode } from "react";

import { BrandMark } from "../components/BrandMark";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { HashCopy } from "../components/ui/HashCopy";
import { Input } from "../components/ui/Input";
import { Kbd } from "../components/ui/Kbd";
import { PageHeader } from "../components/ui/PageHeader";
import { ProvenanceChip } from "../components/ui/ProvenanceChip";
import { cn } from "../lib/cn";

interface SemanticColorToken {
  name: string;
  cssVar: string;
  swatchClass: string;
  usage: string;
}

const SEMANTIC_COLORS: SemanticColorToken[] = [
  { name: "paper", cssVar: "--vl-paper", swatchClass: "bg-paper", usage: "Page background" },
  {
    name: "surface",
    cssVar: "--vl-surface",
    swatchClass: "bg-surface",
    usage: "Cards, panels, inputs",
  },
  { name: "raised", cssVar: "--vl-raised", swatchClass: "bg-raised", usage: "Hover and subtle fills" },
  { name: "ink", cssVar: "--vl-ink", swatchClass: "bg-ink", usage: "Primary text" },
  { name: "muted", cssVar: "--vl-muted", swatchClass: "bg-muted", usage: "Secondary text" },
  {
    name: "hairline",
    cssVar: "--vl-hairline",
    swatchClass: "bg-hairline",
    usage: "1 px rules and borders",
  },
  {
    name: "hairline-strong",
    cssVar: "--vl-hairline-strong",
    swatchClass: "bg-hairline-strong",
    usage: "Hover borders, scrollbars",
  },
  {
    name: "verdict",
    cssVar: "--vl-verdict",
    swatchClass: "bg-verdict",
    usage: "Links and active navigation",
  },
  {
    name: "verdict-solid",
    cssVar: "--vl-verdict-solid",
    swatchClass: "bg-verdict-solid",
    usage: "Primary button fill",
  },
  {
    name: "verified",
    cssVar: "--vl-verified",
    swatchClass: "bg-verified",
    usage: "Verified status text and icons",
  },
  {
    name: "verified-solid",
    cssVar: "--vl-verified-solid",
    swatchClass: "bg-verified-solid",
    usage: "Verified solid fills",
  },
  {
    name: "warning",
    cssVar: "--vl-warning",
    swatchClass: "bg-warning",
    usage: "Warning accents (warning-strong for small text)",
  },
  {
    name: "warning-strong",
    cssVar: "--vl-warning-strong",
    swatchClass: "bg-warning-strong",
    usage: "Warning text (AA on warning-bg)",
  },
  {
    name: "blocked",
    cssVar: "--vl-blocked",
    swatchClass: "bg-blocked",
    usage: "Blocked / tampered status",
  },
  {
    name: "blocked-solid",
    cssVar: "--vl-blocked-solid",
    swatchClass: "bg-blocked-solid",
    usage: "Destructive button fill",
  },
  {
    name: "inferred",
    cssVar: "--vl-inferred",
    swatchClass: "bg-inferred",
    usage: "AI provenance accents only",
  },
  {
    name: "inferred-strong",
    cssVar: "--vl-inferred-strong",
    swatchClass: "bg-inferred-strong",
    usage: "Inferred chip text (AA)",
  },
];

const STATUS_BACKGROUNDS: SemanticColorToken[] = [
  {
    name: "verdict-bg",
    cssVar: "--vl-verdict-bg",
    swatchClass: "bg-verdict-bg",
    usage: "Active nav, info badge",
  },
  {
    name: "verified-bg",
    cssVar: "--vl-verified-bg",
    swatchClass: "bg-verified-bg",
    usage: "Verified badge / attested chip",
  },
  {
    name: "warning-bg",
    cssVar: "--vl-warning-bg",
    swatchClass: "bg-warning-bg",
    usage: "Warning badge / banners",
  },
  {
    name: "blocked-bg",
    cssVar: "--vl-blocked-bg",
    swatchClass: "bg-blocked-bg",
    usage: "Blocked badge / error",
  },
  {
    name: "inferred-bg",
    cssVar: "--vl-inferred-bg",
    swatchClass: "bg-inferred-bg",
    usage: "Inferred provenance chip",
  },
];

const PALETTE_TOKENS = [
  { name: "paper", cssVar: "--vl-palette-paper" },
  { name: "surface", cssVar: "--vl-palette-surface" },
  { name: "ink", cssVar: "--vl-palette-ink" },
  { name: "muted", cssVar: "--vl-palette-muted" },
  { name: "hairline", cssVar: "--vl-palette-hairline" },
  { name: "graphite", cssVar: "--vl-palette-graphite" },
  { name: "panel", cssVar: "--vl-palette-panel" },
  { name: "raised", cssVar: "--vl-palette-raised" },
  { name: "dark-text", cssVar: "--vl-palette-dark-text" },
  { name: "dark-muted", cssVar: "--vl-palette-dark-muted" },
  { name: "dark-hairline", cssVar: "--vl-palette-dark-hairline" },
  { name: "verdict", cssVar: "--vl-palette-verdict" },
  { name: "verified", cssVar: "--vl-palette-verified" },
  { name: "warning", cssVar: "--vl-palette-warning" },
  { name: "blocked", cssVar: "--vl-palette-blocked" },
  { name: "inferred", cssVar: "--vl-palette-inferred" },
] as const;

const SAMPLE_HASH =
  "sha256:9f2c4e1a7b3d5f6081a2b3c4d5e6f708192a3b4c5d6e7f8091a2b3c4d5e6f708";

function TokenSwatch({ name, cssVar, swatchClass, usage }: SemanticColorToken) {
  return (
    <div className="flex items-start gap-3 rounded-md border border-hairline bg-surface p-2.5">
      <div
        className={cn("size-10 shrink-0 rounded-md border border-hairline", swatchClass)}
        aria-hidden="true"
      />
      <div className="min-w-0">
        <p className="text-[13px] font-medium text-ink">{name}</p>
        <p className="truncate font-mono text-xs text-muted">{cssVar}</p>
        <p className="mt-0.5 text-xs text-muted">{usage}</p>
      </div>
    </div>
  );
}

function Section({
  id,
  title,
  description,
  children,
}: {
  id: string;
  title: string;
  description?: string;
  children: ReactNode;
}) {
  return (
    <section aria-labelledby={id} className="flex flex-col gap-3">
      <div>
        <h2 id={id} className="text-base font-semibold tracking-tight text-ink">
          {title}
        </h2>
        {description !== undefined ? (
          <p className="mt-0.5 max-w-2xl text-[13px] text-muted">{description}</p>
        ) : null}
      </div>
      {children}
    </section>
  );
}

export function TokenSheetPage() {
  return (
    <div className="flex flex-col gap-8">
      <PageHeader
        eyebrow="Design system"
        title="The Ledger — tokens"
        description="Single source of truth for colour, type, shape and motion. Components use semantic Tailwind utilities backed by CSS variables; the theme toggle switches every token between light and dark."
      />

      <Section
        id="brand"
        title="Brand & provenance"
        description="Three stacked layers form the V seal — Observed, Inferred, Attested. Provenance chips are the only place the AI-inferred accent appears outside citation affordances."
      >
        <div className="flex flex-col gap-4 rounded-lg border border-hairline bg-surface p-4 shadow-elev-1 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex items-center gap-3">
            <BrandMark className="size-10" />
            <div>
              <p className="text-lg font-semibold tracking-tight text-ink">VeritasLayer</p>
              <p className="text-xs text-muted">The Ledger · calm, editorial, dense with signal</p>
            </div>
          </div>
          <div className="flex flex-wrap gap-2">
            <ProvenanceChip kind="observed" />
            <ProvenanceChip kind="inferred" />
            <ProvenanceChip kind="attested" />
          </div>
        </div>
      </Section>

      <Section
        id="semantic-colors"
        title="Semantic colours"
        description="Role-based tokens. Values switch automatically between the light paper theme and dark graphite theme."
      >
        <div className="grid gap-2.5 sm:grid-cols-2 xl:grid-cols-3">
          {SEMANTIC_COLORS.map((token) => (
            <TokenSwatch key={token.name} {...token} />
          ))}
        </div>
        <div className="grid gap-2.5 sm:grid-cols-2 xl:grid-cols-3">
          {STATUS_BACKGROUNDS.map((token) => (
            <TokenSwatch key={token.name} {...token} />
          ))}
        </div>
      </Section>

      <Section
        id="palette"
        title="Palette constants"
        description="Fixed brand constants from DESIGN §10.1. Semantic tokens map to these and add accessible text variants for dark mode."
      >
        <div className="flex flex-wrap gap-2">
          {PALETTE_TOKENS.map((token) => (
            <div
              key={token.name}
              className="flex items-center gap-2 rounded-md border border-hairline bg-surface px-2 py-1.5"
            >
              <span
                className="size-5 rounded-sm border border-hairline"
                style={{ backgroundColor: `var(${token.cssVar})` }}
                aria-hidden="true"
              />
              <span className="text-xs font-medium text-ink">{token.name}</span>
              <span className="font-mono text-xs text-muted">{token.cssVar}</span>
            </div>
          ))}
        </div>
      </Section>

      <Section
        id="typography"
        title="Typography"
        description="Inter for UI, IBM Plex Mono for data, IDs and hashes (tabular numerals), Newsreader for editorial headlines only. Body 14 px, dense tables 13 px, never below 12 px."
      >
        <div className="grid gap-3 md:grid-cols-3">
          <div className="rounded-lg border border-hairline bg-surface p-4">
            <p className="text-xs font-medium tracking-wide text-muted uppercase">UI · Inter</p>
            <p className="mt-2 text-base font-semibold tracking-tight text-ink">
              Decisions feed
            </p>
            <p className="mt-1 text-sm text-ink">
              Body 14 px — readable, dense, no theatrics.
            </p>
            <p className="mt-1 text-[13px] text-muted">Dense table text 13 px.</p>
          </div>
          <div className="rounded-lg border border-hairline bg-surface p-4">
            <p className="text-xs font-medium tracking-wide text-muted uppercase">
              Data · IBM Plex Mono
            </p>
            <p className="mt-2 font-mono text-[13px] text-ink">seq 1,284,912 · ckp_01J…</p>
            <p className="mt-1 font-mono text-[13px] break-all text-muted">
              sha256:9f2c4e1a7b3d5f60…
            </p>
            <p className="mt-1 text-xs text-muted">Tabular numerals for hashes and sequences.</p>
          </div>
          <div className="rounded-lg border border-hairline bg-surface p-4">
            <p className="text-xs font-medium tracking-wide text-muted uppercase">
              Editorial · Newsreader
            </p>
            <p className="mt-2 font-editorial text-2xl leading-snug text-ink">
              Evidence an auditor can verify offline.
            </p>
            <p className="mt-1 text-xs text-muted">Marketing and docs headlines only.</p>
          </div>
        </div>
      </Section>

      <Section
        id="shape"
        title="Shape, elevation & motion"
        description="1 px rules, 6–8 px radii, subtle elevation, no glass blur. Motion is functional only (150–180 ms) and disabled under prefers-reduced-motion."
      >
        <div className="flex flex-wrap items-end gap-4 rounded-lg border border-hairline bg-surface p-4">
          <div className="flex flex-col items-center gap-1.5">
            <div className="size-12 rounded-sm border border-hairline-strong bg-raised" />
            <span className="font-mono text-xs text-muted">rounded-sm</span>
          </div>
          <div className="flex flex-col items-center gap-1.5">
            <div className="size-12 rounded-md border border-hairline-strong bg-raised" />
            <span className="font-mono text-xs text-muted">rounded-md</span>
          </div>
          <div className="flex flex-col items-center gap-1.5">
            <div className="size-12 rounded-lg border border-hairline-strong bg-raised" />
            <span className="font-mono text-xs text-muted">rounded-lg</span>
          </div>
          <div className="flex flex-col items-center gap-1.5">
            <div className="flex size-12 items-center justify-center rounded-md border border-hairline bg-surface shadow-elev-1">
              <span className="text-xs text-muted">elev-1</span>
            </div>
            <span className="font-mono text-xs text-muted">shadow-elev-1</span>
          </div>
          <div className="flex flex-col items-center gap-1.5">
            <div className="flex size-12 items-center justify-center rounded-md border border-hairline bg-surface shadow-elev-2">
              <span className="text-xs text-muted">elev-2</span>
            </div>
            <span className="font-mono text-xs text-muted">shadow-elev-2</span>
          </div>
          <div className="min-w-48 flex-1 text-xs text-muted">
            <p>
              <span className="font-medium text-ink">Motion:</span> 150 ms fast / 180 ms base,
              cubic-bezier(0.2, 0, 0, 1).
            </p>
            <p className="mt-1">Focus rings use the verdict accent with 2 px offset.</p>
          </div>
        </div>
      </Section>

      <Section id="components" title="Components">
        <div className="flex flex-col gap-4">
          <div className="rounded-lg border border-hairline bg-surface p-4">
            <h3 className="text-[13px] font-semibold text-ink">Buttons</h3>
            <div className="mt-3 flex flex-wrap items-center gap-2">
              <Button>Primary</Button>
              <Button variant="secondary">Secondary</Button>
              <Button variant="ghost">Ghost</Button>
              <Button variant="danger">Destructive</Button>
              <Button size="sm">Small</Button>
              <Button disabled>Disabled</Button>
            </div>
          </div>

          <div className="rounded-lg border border-hairline bg-surface p-4">
            <h3 className="text-[13px] font-semibold text-ink">
              Status badges — icon plus text, never colour alone
            </h3>
            <div className="mt-3 flex flex-wrap items-center gap-2">
              <Badge tone="verified" icon={<CircleCheck className="size-3.5" />}>
                Verified
              </Badge>
              <Badge tone="warning" icon={<AlertTriangle className="size-3.5" />}>
                Warning
              </Badge>
              <Badge tone="blocked" icon={<CircleX className="size-3.5" />}>
                Blocked
              </Badge>
              <Badge tone="info" icon={<Info className="size-3.5" />}>
                Info
              </Badge>
              <Badge tone="neutral" icon={<Clock className="size-3.5" />}>
                Pending
              </Badge>
            </div>
          </div>

          <div className="grid gap-4 md:grid-cols-2">
            <div className="flex flex-col gap-4 rounded-lg border border-hairline bg-surface p-4">
              <h3 className="text-[13px] font-semibold text-ink">Inputs</h3>
              <Input label="Agent name" placeholder="claims-triage" hint="Shown in decision filters." />
              <Input
                label="Policy version"
                defaultValue="v0.0"
                error="Policy version must match v<number>."
              />
            </div>

            <div className="flex flex-col gap-4 rounded-lg border border-hairline bg-surface p-4">
              <h3 className="text-[13px] font-semibold text-ink">Hashes & keyboard</h3>
              <HashCopy value={SAMPLE_HASH} label="sample hash" />
              <p className="text-xs text-muted">Sample value for the token sheet — not a real event.</p>
              <div className="flex flex-wrap items-center gap-2 text-xs text-muted">
                <span>Shortcuts:</span>
                <Kbd>⌘K</Kbd>
                <span>command palette</span>
                <Kbd>g</Kbd>
                <Kbd>d</Kbd>
                <span>go to decisions</span>
                <Kbd>?</Kbd>
                <span>shortcut map</span>
              </div>
            </div>
          </div>
        </div>
      </Section>

      <Section id="accessibility" title="Accessibility rules">
        <ul className="list-inside list-disc space-y-1.5 rounded-lg border border-hairline bg-surface p-4 text-[13px] text-muted">
          <li>WCAG 2.2 AA contrast: 4.5:1 for body text, 3:1 for large text and UI components.</li>
          <li>Status is always icon plus text; colour is never the only signal.</li>
          <li>Visible 2 px focus ring on every interactive element; dialogs trap and restore focus.</li>
          <li>No font below 12 px; hashes wrap instead of overflowing narrow columns.</li>
          <li>prefers-reduced-motion disables transitions and animations.</li>
          <li>No glass blur, gradient text, glow or animated backgrounds.</li>
        </ul>
      </Section>
    </div>
  );
}
