import { QueryClient } from "@tanstack/react-query";

/** Process-wide query client (shared by the router guards and React). */
export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: 1,
      refetchOnWindowFocus: false,
      staleTime: 15_000,
    },
  },
});
