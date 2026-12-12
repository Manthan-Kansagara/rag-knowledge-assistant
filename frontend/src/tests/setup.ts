import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach, vi } from "vitest";

import { resetThemeForTests } from "../hooks/useTheme";

afterEach(() => {
  cleanup();
  window.localStorage.clear();
  resetThemeForTests();
  vi.unstubAllEnvs();
  vi.restoreAllMocks();
});
