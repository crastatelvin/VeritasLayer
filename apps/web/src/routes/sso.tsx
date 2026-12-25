import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Building2, KeyRound, Plus, Trash2 } from "lucide-react";
import { useState } from "react";

import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { EmptyState } from "../components/ui/EmptyState";
import { ErrorState } from "../components/ui/ErrorState";
import { Input } from "../components/ui/Input";
import { PageHeader } from "../components/ui/PageHeader";
import { SkeletonList } from "../components/ui/Skeleton";
import { ApiError } from "../lib/api";
import { formatDateTime } from "../lib/format";
import { sessionQueryOptions } from "../lib/session";
import {
  createSsoProvider,
  deleteSsoProvider,
  fetchSsoProviders,
  JIT_ROLES,
  ssoCallbackUrl,
  updateSsoProvider,
  type SsoProvider,
  type SsoProviderInput,
} from "../lib/sso";

const MANAGE_ROLES = new Set(["owner", "admin"]);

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

function parseGroupMap(value: string): Record<string, string> {
  const mapping: Record<string, string> = {};
  for (const line of value.split("\n")) {
    const [group, role] = line.split("=");
    if (group !== undefined && role !== undefined && group.trim() !== "" && role.trim() !== "") {
      mapping[group.trim()] = role.trim();
    }
  }
  return mapping;
}

function ProviderRow({
  provider,
  canManage,
  onToggle,
  onDelete,
  busy,
}: {
  provider: SsoProvider;
  canManage: boolean;
  onToggle: (provider: SsoProvider) => void;
  onDelete: (provider: SsoProvider) => void;
  busy: boolean;
}) {
  const groups = Object.entries(provider.group_role_map);
  return (
    <li className="rounded-md border border-hairline bg-surface px-4 py-3 shadow-elev-1">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <Building2 className="size-4 text-muted" aria-hidden="true" />
            <span className="break-all text-sm font-medium text-ink">{provider.issuer}</span>
            {provider.enabled ? (
              <Badge tone="verified">enabled</Badge>
            ) : (
              <Badge tone="neutral">disabled</Badge>
            )}
            <Badge tone="info">default {provider.default_role}</Badge>
          </div>
          <p className="mt-1 text-xs text-muted">
            client <span className="font-mono text-ink">{provider.client_id}</span> · domains{" "}
            <span className="font-mono text-ink">{provider.allowed_domains.join(", ")}</span> ·
            scopes <span className="font-mono">{provider.scopes}</span>
          </p>
          {groups.length > 0 ? (
            <p className="mt-1 text-xs text-muted">
              group map:{" "}
              {groups.map(([group, role]) => (
                <span key={group} className="mr-2 font-mono">
                  {group}→{role}
                </span>
              ))}
            </p>
          ) : null}
          <p className="mt-1 text-xs text-muted">Updated {formatDateTime(provider.updated_at)}</p>
        </div>
        {canManage ? (
          <div className="flex shrink-0 items-center gap-2">
            <Button
              variant="secondary"
              size="sm"
              onClick={() => onToggle(provider)}
              disabled={busy}
            >
              <KeyRound className="size-3.5" aria-hidden="true" />
              {provider.enabled ? "Disable" : "Enable"}
            </Button>
            <Button variant="ghost" size="sm" onClick={() => onDelete(provider)} disabled={busy}>
              <Trash2 className="size-3.5" aria-hidden="true" />
              Delete
            </Button>
          </div>
        ) : null}
      </div>
    </li>
  );
}

export function SsoPage() {
  const queryClient = useQueryClient();
  const session = useQuery(sessionQueryOptions());
  const role = session.data?.org.role ?? null;
  const canManage = role !== null && MANAGE_ROLES.has(role);

  const providers = useQuery({
    queryKey: ["sso-providers"],
    queryFn: ({ signal }) => fetchSsoProviders(signal),
  });

  const [issuer, setIssuer] = useState("");
  const [clientId, setClientId] = useState("");
  const [clientSecret, setClientSecret] = useState("");
  const [domains, setDomains] = useState("");
  const [defaultRole, setDefaultRole] = useState("viewer");
  const [groupMap, setGroupMap] = useState("");
  const [enabled, setEnabled] = useState(true);

  function input(): SsoProviderInput {
    return {
      issuer: issuer.trim(),
      client_id: clientId.trim(),
      client_secret: clientSecret === "" ? undefined : clientSecret,
      allowed_domains: domains
        .split(/[,\s]+/)
        .map((item) => item.trim())
        .filter(Boolean),
      default_role: defaultRole,
      group_role_map: parseGroupMap(groupMap),
      enabled,
    };
  }

  const create = useMutation({
    mutationFn: () => createSsoProvider(input()),
    onSuccess: async () => {
      setIssuer("");
      setClientId("");
      setClientSecret("");
      setDomains("");
      setGroupMap("");
      await queryClient.invalidateQueries({ queryKey: ["sso-providers"] });
    },
  });
  const toggle = useMutation({
    mutationFn: (provider: SsoProvider) =>
      updateSsoProvider(provider.id, { enabled: !provider.enabled }),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["sso-providers"] });
    },
  });
  const remove = useMutation({
    mutationFn: (provider: SsoProvider) => deleteSsoProvider(provider.id),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["sso-providers"] });
    },
  });

  const items = providers.data?.items ?? [];
  const mutationError = errorMessage(
    create.error ?? toggle.error ?? remove.error ?? providers.error,
  );
  const busy = toggle.isPending || remove.isPending;

  return (
    <div className="flex flex-col gap-5">
      <PageHeader
        eyebrow="Organization"
        title="Single sign-on"
        description="OIDC providers for console login. Authorization uses the code flow with PKCE, state and nonce, and just-in-time provisioning maps IdP groups to organization roles. Client secrets are encrypted at rest and never returned."
      />

      {mutationError !== null ? (
        <p role="alert" className="text-[13px] font-medium text-blocked">
          {mutationError}
        </p>
      ) : null}

      <section
        aria-labelledby="providers-heading"
        className="flex flex-col gap-3 rounded-lg border border-hairline bg-surface p-4 shadow-elev-1"
      >
        <h2 id="providers-heading" className="text-sm font-semibold text-ink">
          Configured providers
        </h2>
        <p className="text-xs text-muted">
          Redirect URI to register at the IdP:{" "}
          <code className="font-mono text-ink">{ssoCallbackUrl()}</code>
        </p>
        {providers.isError ? (
          <ErrorState
            title="Could not load SSO providers"
            error={providers.error}
            onRetry={() => void providers.refetch()}
          />
        ) : providers.isPending ? (
          <SkeletonList label="Loading providers…" rows={2} />
        ) : items.length === 0 ? (
          <EmptyState
            icon={<Building2 className="size-5" />}
            title="No SSO provider configured"
            description="Add an OIDC issuer, client and allowed email domains to enable single sign-on for this organization."
          />
        ) : (
          <ul className="flex flex-col gap-2">
            {items.map((provider) => (
              <ProviderRow
                key={provider.id}
                provider={provider}
                canManage={canManage}
                onToggle={(item) => toggle.mutate(item)}
                onDelete={(item) => remove.mutate(item)}
                busy={busy}
              />
            ))}
          </ul>
        )}
      </section>

      {canManage ? (
        <section
          aria-label="Add SSO provider"
          className="rounded-lg border border-hairline bg-surface p-4 shadow-elev-1"
        >
          <h2 className="text-sm font-semibold text-ink">Add a provider</h2>
          <div className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            <Input
              label="Issuer URL"
              value={issuer}
              placeholder="https://idp.example.com"
              hint="Discovery is read from /.well-known/openid-configuration."
              onChange={(event) => setIssuer(event.target.value)}
            />
            <Input
              label="Client ID"
              value={clientId}
              onChange={(event) => setClientId(event.target.value)}
            />
            <Input
              label="Client secret"
              type="password"
              value={clientSecret}
              hint="Stored encrypted; never shown again."
              onChange={(event) => setClientSecret(event.target.value)}
            />
            <Input
              label="Allowed email domains"
              value={domains}
              placeholder="example.com, example.org"
              hint="Comma-separated. Only these domains can sign in through this provider."
              onChange={(event) => setDomains(event.target.value)}
            />
            <label className="flex flex-col gap-1.5 text-[13px] font-medium text-ink">
              Default JIT role
              <select
                className="h-9 rounded-md border border-hairline bg-surface px-2 text-sm text-ink"
                value={defaultRole}
                onChange={(event) => setDefaultRole(event.target.value)}
              >
                {JIT_ROLES.map((roleOption) => (
                  <option key={roleOption} value={roleOption}>
                    {roleOption}
                  </option>
                ))}
              </select>
            </label>
            <label className="flex flex-col gap-1.5 text-[13px] font-medium text-ink">
              Group → role map
              <textarea
                className="min-h-20 rounded-md border border-hairline bg-surface px-3 py-2 font-mono text-xs text-ink"
                value={groupMap}
                placeholder={"engineering=developer\nsecurity=admin"}
                onChange={(event) => setGroupMap(event.target.value)}
              />
            </label>
            <label className="flex items-center gap-2 text-[13px] text-ink">
              <input
                type="checkbox"
                checked={enabled}
                onChange={(event) => setEnabled(event.target.checked)}
              />
              Enabled
            </label>
          </div>
          <p className="mt-2 text-xs text-muted">
            The JIT role map never grants Owner. Existing members keep their current role.
          </p>
          <div className="mt-3">
            <Button
              onClick={() => create.mutate()}
              disabled={
                create.isPending ||
                issuer.trim() === "" ||
                clientId.trim() === "" ||
                clientSecret === "" ||
                domains.trim() === ""
              }
            >
              <Plus className="size-4" aria-hidden="true" />
              {create.isPending ? "Saving…" : "Add provider"}
            </Button>
          </div>
        </section>
      ) : (
        <p className="text-sm text-muted">Only Owners and Admins can configure SSO.</p>
      )}
    </div>
  );
}
