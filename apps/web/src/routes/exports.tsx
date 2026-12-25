import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  CheckCircle2,
  Download,
  FileArchive,
  Plus,
  ShieldCheck,
} from "lucide-react";
import { useState } from "react";

import { Badge, type BadgeTone } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { EmptyState } from "../components/ui/EmptyState";
import { ErrorState } from "../components/ui/ErrorState";
import { Input } from "../components/ui/Input";
import { PageHeader } from "../components/ui/PageHeader";
import { SkeletonTable } from "../components/ui/Skeleton";
import { ApiError } from "../lib/api";
import {
  createExport,
  downloadExport,
  fetchExports,
  isExpired,
  type ExportKind,
  type ExportSummary,
} from "../lib/exports";
import { formatDateTime, formatRelative } from "../lib/format";
import { sessionQueryOptions } from "../lib/session";

const EXPORT_ROLES = new Set(["owner", "admin", "auditor", "developer"]);

const STATUS_TONE: Record<string, BadgeTone> = {
  queued: "info",
  building: "warning",
  ready: "verified",
  failed: "blocked",
};

const KIND_LABELS: Record<string, string> = {
  proof_bundle: "Proof bundle",
  evidence_bundle: "Evidence bundle",
  audit_packet: "Audit packet",
};

function errorMessage(error: unknown): string | null {
  if (!error) {
    return null;
  }
  if (error instanceof ApiError) {
    return error.requestId ? `${error.message} (request ${error.requestId})` : error.message;
  }
  if (error instanceof Error) {
    return error.message;
  }
  return "Unexpected error.";
}

function splitIds(value: string): string[] {
  return value
    .split(/[,\s]+/)
    .map((item) => item.trim())
    .filter(Boolean);
}

function toIso(value: string): string | undefined {
  if (value === "") {
    return undefined;
  }
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? undefined : date.toISOString();
}

function saveBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.click();
  URL.revokeObjectURL(url);
}

function ExportRow({
  exported,
  onDownload,
  downloading,
}: {
  exported: ExportSummary;
  onDownload: (exported: ExportSummary) => void;
  downloading: boolean;
}) {
  const expired = isExpired(exported);
  return (
    <tr className="border-b border-hairline last:border-b-0">
      <td className="px-3 py-2 text-ink">{KIND_LABELS[exported.kind] ?? exported.kind}</td>
      <td className="px-3 py-2">
        <Badge tone={STATUS_TONE[exported.status] ?? "neutral"}>{exported.status}</Badge>
        {expired ? (
          <span className="ml-2 text-xs text-muted">expired</span>
        ) : exported.expires_at !== null ? (
          <span className="ml-2 text-xs text-muted" title={exported.expires_at}>
            expires {formatRelative(exported.expires_at)}
          </span>
        ) : null}
      </td>
      <td className="px-3 py-2 text-xs text-muted" title={exported.created_at}>
        {formatDateTime(exported.created_at)}
      </td>
      <td className="px-3 py-2">
        {exported.manifest_hash !== null ? (
          <code className="text-xs text-muted" title={exported.manifest_hash}>
            {exported.manifest_hash.slice(0, 24)}…
          </code>
        ) : exported.error !== null ? (
          <span className="text-xs text-blocked" title={exported.error}>
            {exported.error.slice(0, 80)}
          </span>
        ) : (
          <span className="text-xs text-muted">pending</span>
        )}
      </td>
      <td className="px-3 py-2 text-right">
        {exported.status === "ready" ? (
          <Button
            variant="secondary"
            size="sm"
            onClick={() => onDownload(exported)}
            disabled={expired || downloading}
          >
            <Download className="size-3.5" aria-hidden="true" />
            {downloading ? "Downloading…" : "Download"}
          </Button>
        ) : null}
      </td>
    </tr>
  );
}

export function ExportsPage() {
  const queryClient = useQueryClient();
  const session = useQuery(sessionQueryOptions());
  const role = session.data?.org.role ?? null;
  const auth = session.data?.auth;
  const scopes = session.data?.scopes ?? [];
  const canExport =
    auth === "api_key" ? scopes.includes("read") : role !== null && EXPORT_ROLES.has(role);

  const [kind, setKind] = useState<ExportKind>("proof_bundle");
  const [streamIds, setStreamIds] = useState("");
  const [decisionIds, setDecisionIds] = useState("");
  const [fromTime, setFromTime] = useState("");
  const [toTime, setToTime] = useState("");
  const [includePayloads, setIncludePayloads] = useState<"none" | "redacted">("none");
  const [downloadError, setDownloadError] = useState<string | null>(null);
  const [downloadingId, setDownloadingId] = useState<string | null>(null);

  const exports = useInfiniteQuery({
    queryKey: ["exports"],
    queryFn: ({ pageParam, signal }) => fetchExports(pageParam, signal),
    initialPageParam: null as string | null,
    getNextPageParam: (lastPage) => lastPage.next_cursor,
  });
  const items = exports.data?.pages.flatMap((page) => page.items) ?? [];

  const scope = {
    stream_ids: splitIds(streamIds),
    decision_ids: splitIds(decisionIds),
    from_time: toIso(fromTime),
    to_time: toIso(toTime),
  };
  const hasScope =
    scope.stream_ids.length > 0 ||
    scope.decision_ids.length > 0 ||
    scope.from_time !== undefined ||
    scope.to_time !== undefined;

  const create = useMutation({
    mutationFn: () =>
      createExport({
        kind,
        stream_ids: scope.stream_ids,
        decision_ids: scope.decision_ids,
        from_time: scope.from_time,
        to_time: scope.to_time,
        include_payloads: includePayloads,
      }),
    onSuccess: async () => {
      setStreamIds("");
      setDecisionIds("");
      await queryClient.invalidateQueries({ queryKey: ["exports"] });
    },
  });

  async function onDownload(exported: ExportSummary) {
    setDownloadError(null);
    setDownloadingId(exported.id);
    try {
      const { blob, filename } = await downloadExport(exported.id);
      saveBlob(blob, filename);
    } catch (error) {
      setDownloadError(error instanceof Error ? error.message : "Download failed.");
    } finally {
      setDownloadingId(null);
    }
  }

  const createError = errorMessage(create.error);

  return (
    <div className="flex flex-col gap-5">
      <PageHeader
        eyebrow="Evidence"
        title="Exports"
        description="Verifiable evidence and proof bundles plus print-ready audit packets. Every bundle is verified with the offline verifier before it is marked ready, and every download is recorded in the access ledger."
      />

      {canExport ? (
        <section
          aria-label="Create export"
          className="rounded-lg border border-hairline bg-surface p-4 shadow-elev-1"
        >
          <h2 className="text-sm font-semibold text-ink">New export</h2>
          <div className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            <label className="flex flex-col gap-1.5 text-[13px] font-medium text-ink">
              Kind
              <select
                className="h-9 rounded-md border border-hairline bg-surface px-2 text-sm text-ink"
                value={kind}
                onChange={(event) => setKind(event.target.value as ExportKind)}
              >
                <option value="proof_bundle">Proof bundle</option>
                <option value="evidence_bundle">Evidence bundle</option>
                <option value="audit_packet">Audit packet (report + summary + bundle)</option>
              </select>
            </label>
            <label className="flex flex-col gap-1.5 text-[13px] font-medium text-ink">
              Payloads
              <select
                className="h-9 rounded-md border border-hairline bg-surface px-2 text-sm text-ink"
                value={includePayloads}
                onChange={(event) =>
                  setIncludePayloads(event.target.value as "none" | "redacted")
                }
              >
                <option value="none">None</option>
                <option value="redacted">Redacted plaintext</option>
              </select>
            </label>
            <Input
              label="Stream IDs (optional)"
              value={streamIds}
              hint="Comma-separated, e.g. agent:support:production"
              onChange={(event) => setStreamIds(event.target.value)}
            />
            <Input
              label="Decision IDs (optional)"
              value={decisionIds}
              hint="Comma-separated decision identifiers."
              onChange={(event) => setDecisionIds(event.target.value)}
            />
            <Input
              label="From (optional)"
              type="datetime-local"
              value={fromTime}
              onChange={(event) => setFromTime(event.target.value)}
            />
            <Input
              label="To (optional)"
              type="datetime-local"
              value={toTime}
              onChange={(event) => setToTime(event.target.value)}
            />
          </div>
          <p className="mt-2 text-xs text-muted">
            At least one scope is required. Audit packets contain <code>report.html</code>,{" "}
            <code>summary.json</code>, the bundle files and a README with verifier instructions.
          </p>
          {createError !== null ? (
            <p role="alert" className="mt-2 text-[13px] font-medium text-blocked">
              {createError}
            </p>
          ) : null}
          <div className="mt-3">
            <Button
              onClick={() => create.mutate()}
              disabled={create.isPending || !hasScope}
            >
              <Plus className="size-4" aria-hidden="true" />
              {create.isPending ? "Building…" : "Create export"}
            </Button>
          </div>
        </section>
      ) : null}

      <section aria-labelledby="export-list-heading" className="flex flex-col gap-3">
        <h2 id="export-list-heading" className="text-lg font-semibold text-ink">
          Export history
        </h2>
        {exports.isError ? (
          <ErrorState
            title="Could not load exports"
            error={exports.error}
            onRetry={() => void exports.refetch()}
          />
        ) : null}
        {downloadError !== null ? (
          <p role="alert" className="text-[13px] font-medium text-blocked">
            {downloadError}
          </p>
        ) : null}
        {exports.isPending ? (
          <SkeletonTable label="Loading exports…" rows={5} />
        ) : exports.isError ? null : items.length === 0 ? (
          <EmptyState
            icon={<FileArchive className="size-5" />}
            title="No exports yet"
            description="Create a proof bundle for selected decisions, an evidence bundle for whole streams, or an audit packet for an auditor."
          />
        ) : (
          <div role="region" aria-label="Exports" tabIndex={0} className="vl-scrollbar overflow-x-auto rounded-lg border border-hairline bg-surface shadow-elev-1">
            <table className="w-full text-left text-[13px]">
              <caption className="sr-only">Exports for this organization</caption>
              <thead className="border-b border-hairline text-xs text-muted">
                <tr>
                  <th scope="col" className="px-3 py-2 font-medium">
                    Kind
                  </th>
                  <th scope="col" className="px-3 py-2 font-medium">
                    Status
                  </th>
                  <th scope="col" className="px-3 py-2 font-medium">
                    Created
                  </th>
                  <th scope="col" className="px-3 py-2 font-medium">
                    Manifest hash / error
                  </th>
                  <th scope="col" className="px-3 py-2 text-right font-medium">
                    <span className="sr-only">Actions</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {items.map((exported) => (
                  <ExportRow
                    key={exported.id}
                    exported={exported}
                    onDownload={(item) => void onDownload(item)}
                    downloading={downloadingId === exported.id}
                  />
                ))}
              </tbody>
            </table>
          </div>
        )}
        {exports.hasNextPage ? (
          <div>
            <Button
              variant="secondary"
              size="sm"
              onClick={() => void exports.fetchNextPage()}
              disabled={exports.isFetchingNextPage}
            >
              {exports.isFetchingNextPage ? "Loading…" : "Load more"}
            </Button>
          </div>
        ) : null}
      </section>

      <section
        aria-labelledby="verify-heading"
        className="rounded-lg border border-hairline bg-surface p-4 shadow-elev-1"
      >
        <h2 id="verify-heading" className="flex items-center gap-2 text-sm font-semibold text-ink">
          <ShieldCheck className="size-4 text-verified" aria-hidden="true" />
          Verify offline
        </h2>
        <p className="mt-1.5 max-w-3xl text-[13px] text-muted">
          Every downloaded ZIP can be verified on a clean machine with no network access using
          the standalone verifier. Copy the fingerprint from <code>manifest.json</code> (or{" "}
          <code>keys.json</code>) inside the bundle:
        </p>
        <pre tabIndex={0} className="mt-2 overflow-x-auto rounded-md border border-hairline bg-raised px-3 py-2 font-mono text-xs text-ink">
          {`veritas-verify veritas-export-<id>.zip --trust <fingerprint>`}
        </pre>
        <p className="mt-2 flex items-start gap-1.5 text-xs text-muted">
          <CheckCircle2 className="mt-0.5 size-3.5 shrink-0 text-verified" aria-hidden="true" />
          Exit code 0 means the bundle is valid; 1 means invalid; 2 means a usage or IO error.
          Tampered, truncated or reordered bundles fail verification.
        </p>
        {!canExport ? (
          <p className="mt-2 flex items-start gap-1.5 text-xs text-muted">
            <AlertTriangle className="mt-0.5 size-3.5 shrink-0 text-warning" aria-hidden="true" />
            Your role can view exports but not create or download them.
          </p>
        ) : null}
      </section>
    </div>
  );
}
