import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach } from "vitest";

afterEach(() => {
  cleanup();
  window.localStorage.clear();
  const root = document.documentElement;
  root.classList.remove("dark");
  root.removeAttribute("data-theme");
  root.removeAttribute("data-density");
});
