import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { DensityProvider, useDensity } from "./density";
import { ThemeProvider, useTheme } from "./theme";

function ThemeProbe() {
  const { theme, toggleTheme } = useTheme();
  return (
    <button type="button" onClick={toggleTheme}>
      {theme}
    </button>
  );
}

function DensityProbe() {
  const { density, toggleDensity } = useDensity();
  return (
    <button type="button" onClick={toggleDensity}>
      {density}
    </button>
  );
}

describe("theme provider", () => {
  it("toggles light/dark, updates the document and persists the preference", () => {
    document.documentElement.dataset["theme"] = "light";
    render(
      <ThemeProvider>
        <ThemeProbe />
      </ThemeProvider>,
    );
    expect(screen.getByRole("button").textContent).toBe("light");

    fireEvent.click(screen.getByRole("button"));

    expect(screen.getByRole("button").textContent).toBe("dark");
    expect(document.documentElement.classList.contains("dark")).toBe(true);
    expect(document.documentElement.dataset["theme"]).toBe("dark");
    expect(window.localStorage.getItem("vl-theme")).toBe("dark");
  });
});

describe("density provider", () => {
  it("defaults to comfortable, toggles compact and persists the preference", () => {
    document.documentElement.dataset["density"] = "comfortable";
    render(
      <DensityProvider>
        <DensityProbe />
      </DensityProvider>,
    );
    expect(screen.getByRole("button").textContent).toBe("comfortable");

    fireEvent.click(screen.getByRole("button"));

    expect(screen.getByRole("button").textContent).toBe("compact");
    expect(document.documentElement.dataset["density"]).toBe("compact");
    expect(window.localStorage.getItem("vl-density")).toBe("compact");

    fireEvent.click(screen.getByRole("button"));
    expect(document.documentElement.dataset["density"]).toBe("comfortable");
    expect(window.localStorage.getItem("vl-density")).toBe("comfortable");
  });

  it("hydrates from the data-density attribute set by the inline boot script", () => {
    document.documentElement.dataset["density"] = "compact";
    render(
      <DensityProvider>
        <DensityProbe />
      </DensityProvider>,
    );
    expect(screen.getByRole("button").textContent).toBe("compact");
  });
});
