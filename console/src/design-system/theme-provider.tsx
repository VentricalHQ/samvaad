import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";

// ThemeProvider owns the two remembered display prefs (UI-TRD §4.2/§4.5): color theme
// (light/dark) and table density (comfortable/compact). It writes the `.dark` class and a
// `data-density` attribute onto <html>; every token in tokens.css keys off those, so the
// whole app reskins without per-component logic. Both prefs persist in localStorage; theme
// falls back to the OS `prefers-color-scheme` on first visit.

type Theme = "light" | "dark";
type Density = "comfortable" | "compact";

const THEME_KEY = "voice.ui.theme";
const DENSITY_KEY = "voice.ui.density";

type ThemeState = {
  theme: Theme;
  density: Density;
  toggleTheme: () => void;
  setTheme: (t: Theme) => void;
  toggleDensity: () => void;
};

const ThemeContext = createContext<ThemeState | null>(null);

function initialTheme(): Theme {
  const saved = localStorage.getItem(THEME_KEY);
  if (saved === "light" || saved === "dark") return saved;
  return window.matchMedia?.("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}

function initialDensity(): Density {
  return localStorage.getItem(DENSITY_KEY) === "compact" ? "compact" : "comfortable";
}

export function ThemeProvider({ children }: { children: ReactNode }) {
  const [theme, setThemeState] = useState<Theme>(initialTheme);
  const [density, setDensity] = useState<Density>(initialDensity);

  useEffect(() => {
    const root = document.documentElement;
    root.classList.toggle("dark", theme === "dark");
    localStorage.setItem(THEME_KEY, theme);
  }, [theme]);

  useEffect(() => {
    document.documentElement.setAttribute("data-density", density);
    localStorage.setItem(DENSITY_KEY, density);
  }, [density]);

  const setTheme = useCallback((t: Theme) => setThemeState(t), []);
  const toggleTheme = useCallback(() => setThemeState((t) => (t === "dark" ? "light" : "dark")), []);
  const toggleDensity = useCallback(
    () => setDensity((d) => (d === "compact" ? "comfortable" : "compact")),
    [],
  );

  return (
    <ThemeContext.Provider value={{ theme, density, setTheme, toggleTheme, toggleDensity }}>
      {children}
    </ThemeContext.Provider>
  );
}

export function useTheme(): ThemeState {
  const ctx = useContext(ThemeContext);
  if (!ctx) throw new Error("useTheme outside ThemeProvider");
  return ctx;
}
