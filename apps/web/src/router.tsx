import { createRootRoute, createRoute, createRouter, Outlet, ScrollRestoration } from "@tanstack/react-router";

import { AppShell } from "./components/AppShell";
import { LoginPage } from "./routes/login";
import { NotFoundPage } from "./routes/not-found";
import { OverviewPage } from "./routes/overview";
import { TokenSheetPage } from "./routes/tokens";

function RootLayout() {
  return (
    <>
      <ScrollRestoration />
      <Outlet />
    </>
  );
}

const rootRoute = createRootRoute({
  component: RootLayout,
  notFoundComponent: NotFoundPage,
});

const appLayoutRoute = createRoute({
  getParentRoute: () => rootRoute,
  id: "app-layout",
  component: AppShell,
});

const indexRoute = createRoute({
  getParentRoute: () => appLayoutRoute,
  path: "/",
  component: OverviewPage,
});

const tokensRoute = createRoute({
  getParentRoute: () => appLayoutRoute,
  path: "/design/tokens",
  component: TokenSheetPage,
});

const loginRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/login",
  component: LoginPage,
});

const routeTree = rootRoute.addChildren([
  appLayoutRoute.addChildren([indexRoute, tokensRoute]),
  loginRoute,
]);

export const router = createRouter({
  routeTree,
  defaultPreload: "intent",
  scrollRestoration: true,
});

declare module "@tanstack/react-router" {
  interface Register {
    router: typeof router;
  }
}
