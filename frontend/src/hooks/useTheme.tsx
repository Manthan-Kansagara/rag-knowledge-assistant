import { useCallback, useEffect, useState } from "react";

export type Theme = "light" | "dark";

export const THEME_STORAGE_KEY = "rag_assistant_theme";

const listeners = new Set<(theme: Theme) => void>();

function readSavedTheme(): Theme | null {
  if (typeof window === "undefined") {
    return null;
  }
  try {
    const raw = window.localStorage.getItem(THEME_STORAGE_KEY);
    if (raw === "light" || raw === "dark") {
      return raw;
    }
  } catch {
    // Ignore storage access errors in restricted environments.
  }
  return null;
}

function getSystemTheme(): Theme {
  if (typeof window === "undefined" || typeof window.matchMedia !== "function") {
    return "light";
  }
  return window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}

export function resolveInitialTheme(): Theme {
  return readSavedTheme() ?? getSystemTheme();
}

function applyThemeToDocument(theme: Theme): void {
  if (typeof document === "undefined") {
    return;
  }
  document.documentElement.classList.toggle("dark", theme === "dark");
}

function notifyThemeChange(theme: Theme): void {
  applyThemeToDocument(theme);
  for (const listener of listeners) {
    listener(theme);
  }
}

export function resetThemeForTests(): void {
  applyThemeToDocument("light");
  for (const listener of listeners) {
    listener("light");
  }
}

export function useTheme() {
  const [theme, setThemeState] = useState<Theme>(() => resolveInitialTheme());

  useEffect(() => {
    applyThemeToDocument(theme);
  }, [theme]);

  useEffect(() => {
    listeners.add(setThemeState);

    if (typeof window !== "undefined" && typeof window.matchMedia === "function") {
      const mediaQuery = window.matchMedia("(prefers-color-scheme: dark)");
      const handleMediaChange = (event: MediaQueryListEvent) => {
        if (readSavedTheme() === null) {
          const next = event.matches ? "dark" : "light";
          notifyThemeChange(next);
        }
      };
      mediaQuery.addEventListener("change", handleMediaChange);
      return () => {
        listeners.delete(setThemeState);
        mediaQuery.removeEventListener("change", handleMediaChange);
      };
    }

    return () => {
      listeners.delete(setThemeState);
    };
  }, []);

  const setTheme = useCallback((next: Theme) => {
    try {
      window.localStorage.setItem(THEME_STORAGE_KEY, next);
    } catch {
      // Ignore storage access errors.
    }
    notifyThemeChange(next);
  }, []);

  const toggleTheme = useCallback(() => {
    setTheme(theme === "dark" ? "light" : "dark");
  }, [setTheme, theme]);

  return {
    theme,
    isDark: theme === "dark",
    setTheme,
    toggleTheme,
  };
}
