import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";

export type Density = "comfortable" | "compact";

export const DENSITY_STORAGE_KEY = "vl-density";

interface DensityContextValue {
  density: Density;
  setDensity: (density: Density) => void;
  toggleDensity: () => void;
}

const DensityContext = createContext<DensityContextValue | null>(null);

function readInitialDensity(): Density {
  if (typeof document !== "undefined") {
    const attr = document.documentElement.getAttribute("data-density");
    if (attr === "comfortable" || attr === "compact") {
      return attr;
    }
  }
  return "comfortable";
}

export function DensityProvider({ children }: { children: ReactNode }) {
  const [density, setDensityState] = useState<Density>(readInitialDensity);

  useEffect(() => {
    document.documentElement.dataset["density"] = density;
    try {
      window.localStorage.setItem(DENSITY_STORAGE_KEY, density);
    } catch {
      // Private browsing or blocked storage: the density still applies for this session.
    }
  }, [density]);

  const setDensity = useCallback((next: Density) => {
    setDensityState(next);
  }, []);

  const toggleDensity = useCallback(() => {
    setDensityState((current) => (current === "comfortable" ? "compact" : "comfortable"));
  }, []);

  const value = useMemo<DensityContextValue>(
    () => ({ density, setDensity, toggleDensity }),
    [density, setDensity, toggleDensity],
  );

  return <DensityContext.Provider value={value}>{children}</DensityContext.Provider>;
}

export function useDensity(): DensityContextValue {
  const context = useContext(DensityContext);
  if (context === null) {
    throw new Error("useDensity must be used inside <DensityProvider>");
  }
  return context;
}
