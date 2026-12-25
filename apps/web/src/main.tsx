import { QueryClientProvider } from "@tanstack/react-query";
import { RouterProvider } from "@tanstack/react-router";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import { DensityProvider } from "./lib/density";
import { ThemeProvider } from "./lib/theme";
import { queryClient } from "./lib/query";
import { router } from "./router";
import "./styles/app.css";

const rootElement = document.getElementById("root");
if (rootElement === null) {
  throw new Error("Root element #root not found");
}

createRoot(rootElement).render(
  <StrictMode>
    <ThemeProvider>
      <DensityProvider>
        <QueryClientProvider client={queryClient}>
          <RouterProvider router={router} />
        </QueryClientProvider>
      </DensityProvider>
    </ThemeProvider>
  </StrictMode>,
);
