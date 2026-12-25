import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, CheckCircle2, Gauge } from "lucide-react";

import { Badge, type BadgeTone } from "../components/ui/Badge";
import { ErrorState } from "../components/ui/ErrorState";
import { PageHeader } from "../components/ui/PageHeader";
import { SkeletonTable } from "../components/ui/Skeleton";
import { formatDateTime } from "../lib/format";
import { fetchPlan, fetchUsage, type UsageMetric } from "../lib/usage";

const STATE_TONE: Record<string, BadgeTone> = {
  ok: "verified",
  warning: "warning",
  exceeded: "blocked",
  unlimited: "neutral",
};

const STATE_LABEL: Record<string, string> = {
  ok: "Within limit",
  warning: "Approaching limit",
  exceeded: "Limit reached",
  unlimited: "Unlimited",
};

function formatBytes(value: number): string {
  if (value < 1024) {
    return `${value} B`;
  }
  const units = ["KiB", "MiB", "GiB", "TiB"];
  let size = value;
  let unit = "B";
  for (const next of units) {
    if (size < 1024) {
      break;
    }
    size /= 1024;
    unit = next;
  }
  return `${size.toFixed(1)} ${unit}`;
}

function formatQuantity(metric: UsageMetric): string {
  if (metric.metric === "storage_bytes") {
    return formatBytes(metric.quantity);
  }
  return metric.quantity.toLocaleString();
}

function formatLimit(metric: UsageMetric, limit: number | null): string {
  if (limit === null) {
    return "unlimited";
  }
  return metric.metric === "storage_bytes" ? formatBytes(limit) : limit.toLocaleString();
}

function Meter({ metric }: { metric: UsageMetric }) {
  const percent = metric.percent ?? 0;
  const width = Math.min(100, percent);
  return (
    <li className="rounded-lg border border-hairline bg-surface px-4 py-3 shadow-elev-1">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="text-sm font-medium text-ink">{metric.label}</span>
        <Badge tone={STATE_TONE[metric.state] ?? "neutral"}>
          {STATE_LABEL[metric.state] ?? metric.state}
        </Badge>
      </div>
      <div
        role="progressbar"
        aria-label={`${metric.label} usage`}
        aria-valuemin={0}
        aria-valuemax={metric.limit ?? 100}
        aria-valuenow={Math.min(metric.quantity, metric.limit ?? metric.quantity)}
        aria-valuetext={`${formatQuantity(metric)} of ${formatLimit(metric, metric.limit)}`}
        className="mt-2 h-2 w-full overflow-hidden rounded-full bg-raised"
      >
        <div
          className={
            metric.state === "exceeded"
              ? "h-full rounded-full bg-blocked"
              : metric.state === "warning"
                ? "h-full rounded-full bg-warning"
                : "h-full rounded-full bg-verdict-solid"
          }
          style={{ width: `${width}%` }}
        />
      </div>
      <p className="mt-1.5 text-xs text-muted">
        {formatQuantity(metric)} of {formatLimit(metric, metric.limit)}
        {metric.percent !== null ? ` · ${metric.percent}%` : ""}
        {metric.soft_cap !== null ? ` · warning at ${formatLimit(metric, metric.soft_cap)}` : ""}
      </p>
    </li>
  );
}

export function UsagePage() {
  const usage = useQuery({
    queryKey: ["usage"],
    queryFn: ({ signal }) => fetchUsage(signal),
  });
  const plan = useQuery({
    queryKey: ["plan"],
    queryFn: ({ signal }) => fetchPlan(signal),
  });

  return (
    <div className="flex flex-col gap-5">
      <PageHeader
        eyebrow="Organization"
        title="Usage"
        description="Current-period meters against your plan limits. Ledger events and stored ciphertext are metered as they are written; seats are counted from organization memberships."
      />

      {usage.isError || plan.isError ? (
        <ErrorState
          title="Could not load usage"
          error={usage.error ?? plan.error}
          onRetry={() => {
            void usage.refetch();
            void plan.refetch();
          }}
        />
      ) : usage.isPending || plan.isPending ? (
        <SkeletonTable label="Loading usage…" rows={5} />
      ) : (
        <>
          <section
            aria-label="Current plan"
            className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-hairline bg-surface px-4 py-3 shadow-elev-1"
          >
            <div>
              <p className="text-xs font-medium tracking-wide text-muted uppercase">Plan</p>
              <p className="mt-0.5 flex items-center gap-2 text-lg font-semibold text-ink">
                <Gauge className="size-5 text-verdict" aria-hidden="true" />
                {plan.data.plan_name}
              </p>
            </div>
            <p className="text-xs text-muted">
              Period {formatDateTime(usage.data.period_start)} →{" "}
              {formatDateTime(usage.data.period_end)}
            </p>
          </section>

          {usage.data.warnings.length > 0 ? (
            <div
              role="status"
              className="flex items-start gap-2.5 rounded-lg border border-warning/30 bg-warning-bg px-4 py-3 text-sm"
            >
              <AlertTriangle className="mt-0.5 size-4 shrink-0 text-warning" aria-hidden="true" />
              <div>
                <p className="font-medium text-ink">Approaching a plan limit</p>
                <ul className="mt-1 list-disc pl-4 text-[13px] text-muted">
                  {usage.data.warnings.map((warning) => (
                    <li key={warning}>{warning}</li>
                  ))}
                </ul>
              </div>
            </div>
          ) : (
            <p className="flex items-center gap-1.5 text-[13px] text-muted">
              <CheckCircle2 className="size-4 text-verified" aria-hidden="true" />
              All meters are within their plan limits.
            </p>
          )}

          <section aria-labelledby="meters-heading" className="flex flex-col gap-3">
            <h2 id="meters-heading" className="text-lg font-semibold text-ink">
              Meters
            </h2>
            <ul className="grid gap-3 sm:grid-cols-2">
              {usage.data.metrics.map((metric) => (
                <Meter key={metric.metric} metric={metric} />
              ))}
            </ul>
          </section>

          <section aria-labelledby="plans-heading" className="flex flex-col gap-3">
            <h2 id="plans-heading" className="text-lg font-semibold text-ink">
              Plan catalog
            </h2>
            <div role="region" aria-label="Plan catalog table" tabIndex={0} className="vl-scrollbar overflow-x-auto rounded-lg border border-hairline bg-surface shadow-elev-1">
              <table className="w-full text-left text-[13px]">
                <caption className="sr-only">Available plans and their limits</caption>
                <thead className="border-b border-hairline text-xs text-muted">
                  <tr>
                    <th scope="col" className="px-3 py-2 font-medium">
                      Plan
                    </th>
                    <th scope="col" className="px-3 py-2 font-medium">
                      Events / month
                    </th>
                    <th scope="col" className="px-3 py-2 font-medium">
                      Explanations / month
                    </th>
                    <th scope="col" className="px-3 py-2 font-medium">
                      Storage
                    </th>
                    <th scope="col" className="px-3 py-2 font-medium">
                      Seats
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {plan.data.plans.map((item) => (
                    <tr key={item.key} className="border-b border-hairline last:border-b-0">
                      <th scope="row" className="px-3 py-2 font-medium text-ink">
                        {item.name}
                        {item.current ? <Badge tone="info" className="ml-2">current</Badge> : null}
                      </th>
                      {(
                        [
                          "events_per_month",
                          "explanations_per_month",
                          "storage_bytes",
                          "seats",
                        ] as const
                      ).map((field) => {
                        const value = item.limits[field] ?? null;
                        return (
                          <td key={field} className="px-3 py-2 text-muted">
                            {value === null
                              ? "Unlimited"
                              : field === "storage_bytes"
                                ? formatBytes(value)
                                : value.toLocaleString()}
                          </td>
                        );
                      })}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <p className="text-xs text-muted">
              Soft caps warn at {Math.round(plan.data.soft_cap_ratio * 100)}% of a limit. Hard
              caps reject new ingest with a 402 before anything is acknowledged; existing data
              is never dropped. Unlimited entries are set by contract, and plans are assigned by
              the operator (no payment provider in Community Edition).
            </p>
          </section>
        </>
      )}
    </div>
  );
}
