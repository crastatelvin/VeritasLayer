import type { QueryClient } from "@tanstack/react-query";
import {
  createRootRouteWithContext,
  createRoute,
  createRouter,
  Outlet,
  redirect,
  useRouterState,
} from "@tanstack/react-router";

import { AppShell } from "./components/AppShell";
import { ApprovalDetailPage } from "./routes/approval-detail";
import { ApprovalsPage } from "./routes/approvals";
import { CompliancePage } from "./routes/compliance";
import { DataPage } from "./routes/data";
import { ExportsPage } from "./routes/exports";
import { AuditLogPage } from "./routes/audit-log";
import { LiveTailPage } from "./routes/live";
import { UsagePage } from "./routes/usage";
import { SsoPage } from "./routes/sso";
import { SearchPage } from "./routes/search-results";
import { isUnauthenticated } from "./lib/api";
import { queryClient } from "./lib/query";
import { sessionQueryOptions } from "./lib/session";
import { DecisionDetailPage } from "./routes/decision-detail";
import { DecisionsPage } from "./routes/decisions";
import { IncidentDetailPage } from "./routes/incident-detail";
import { IncidentsPage } from "./routes/incidents";
import { IntegrityPage } from "./routes/integrity";
import { LoginPage } from "./routes/login";
import { NotFoundPage } from "./routes/not-found";
import { OnboardingPage } from "./routes/onboarding";
import { OverviewPage } from "./routes/overview";
import { PoliciesPage } from "./routes/policies";
import { PolicyStudioPage } from "./routes/policy-studio";
import { AcceptInvitePage } from "./routes/accept-invite";
import { ForgotPasswordPage } from "./routes/forgot-password";
import { RegisterPage } from "./routes/register";
import { ResetPasswordPage } from "./routes/reset-password";
import {
  decisionSearchSchema,
  detailSearchSchema,
  loginSearchSchema,
  searchPageSchema,
  tokenSearchSchema,
} from "./routes/search";
import { TokenSheetPage } from "./routes/tokens";

export interface RouterContext {
  queryClient: QueryClient;
}

const PUBLIC_AUTH_PATHS = new Set([
  "/login",
  "/register",
  "/forgot-password",
  "/reset-password",
  "/accept-invite",
]);

const BARE_PATHS = new Set([...PUBLIC_AUTH_PATHS, "/onboarding"]);

function RootLayout() {
  const pathname = useRouterState({ select: (state) => state.location.pathname });
  return BARE_PATHS.has(pathname) ? <Outlet /> : <AppShell />;
}

const rootRoute = createRootRouteWithContext<RouterContext>()({
  component: RootLayout,
  notFoundComponent: NotFoundPage,
  beforeLoad: async ({ context, location }) => {
    if (PUBLIC_AUTH_PATHS.has(location.pathname)) {
      return;
    }
    try {
      await context.queryClient.ensureQueryData(sessionQueryOptions());
    } catch (error) {
      if (isUnauthenticated(error)) {
        throw redirect({ to: "/login", search: { redirect: location.href } });
      }
      throw error;
    }
  },
});

const indexRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/",
  component: OverviewPage,
});

const tokensRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/design/tokens",
  component: TokenSheetPage,
});

const decisionsRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/decisions",
  validateSearch: decisionSearchSchema,
  component: DecisionsPage,
});

const decisionDetailRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/decisions/$decisionId",
  validateSearch: detailSearchSchema,
  component: DecisionDetailPage,
});

const complianceRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/compliance",
  component: CompliancePage,
});

const dataRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/data",
  component: DataPage,
});

const exportsRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/exports",
  component: ExportsPage,
});

const searchRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/search",
  validateSearch: searchPageSchema,
  component: SearchPage,
});

const auditRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/audit",
  component: AuditLogPage,
});

const liveRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/live",
  component: LiveTailPage,
});

const usageRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/usage",
  component: UsagePage,
});

const ssoRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/sso",
  component: SsoPage,
});

const integrityRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/integrity",
  component: IntegrityPage,
});

const policiesRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/policies",
  component: PoliciesPage,
});

const incidentsRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/incidents",
  component: IncidentsPage,
});

const incidentDetailRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/incidents/$incidentId",
  component: IncidentDetailPage,
});

const approvalsRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/approvals",
  component: ApprovalsPage,
});

const approvalDetailRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/approvals/$approvalId",
  component: ApprovalDetailPage,
});

const policyStudioRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/policies/$policyId",
  component: PolicyStudioPage,
});

const loginRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/login",
  validateSearch: loginSearchSchema,
  component: LoginPage,
});

const registerRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/register",
  component: RegisterPage,
});

const forgotPasswordRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/forgot-password",
  component: ForgotPasswordPage,
});

const resetPasswordRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/reset-password",
  validateSearch: tokenSearchSchema,
  component: ResetPasswordPage,
});

const acceptInviteRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/accept-invite",
  validateSearch: tokenSearchSchema,
  component: AcceptInvitePage,
});

const onboardingRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/onboarding",
  component: OnboardingPage,
});

const routeTree = rootRoute.addChildren([
  indexRoute,
  tokensRoute,
  decisionsRoute,
  decisionDetailRoute,
  complianceRoute,
  dataRoute,
  exportsRoute,
  searchRoute,
  auditRoute,
  liveRoute,
  usageRoute,
  ssoRoute,
  integrityRoute,
  policiesRoute,
  policyStudioRoute,
  approvalsRoute,
  approvalDetailRoute,
  incidentsRoute,
  incidentDetailRoute,
  loginRoute,
  registerRoute,
  forgotPasswordRoute,
  resetPasswordRoute,
  acceptInviteRoute,
  onboardingRoute,
]);

export const router = createRouter({
  routeTree,
  context: { queryClient },
  defaultPreload: "intent",
  scrollRestoration: true,
});

declare module "@tanstack/react-router" {
  interface Register {
    router: typeof router;
  }
}
