import { Moon, Sun } from "lucide-react";
import { create } from "zustand";

export type Theme = "dark" | "light";
const KEY = "mh-theme";

function stored(): Theme {
  try {
    return localStorage.getItem(KEY) === "light" ? "light" : "dark";
  } catch {
    return "dark";
  }
}

function apply(theme: Theme) {
  document.documentElement.dataset.theme = theme;
  document
    .querySelector('meta[name="theme-color"]')
    ?.setAttribute("content", theme === "dark" ? "#07070C" : "#F7F6FC");
}

export const useTheme = create<{ theme: Theme; toggle: () => void }>(
  (set, get) => ({
    theme: stored(),
    toggle: () => {
      const theme: Theme = get().theme === "dark" ? "light" : "dark";
      try {
        localStorage.setItem(KEY, theme);
      } catch {
        // Private browsing: the choice simply lasts for this page.
      }
      apply(theme);
      set({ theme });
    },
  }),
);

/** Applies the saved theme before the first render to avoid a flash. */
export function initTheme() {
  apply(useTheme.getState().theme);
}

export function ThemeToggle({ className = "" }: { className?: string }) {
  const { theme, toggle } = useTheme();
  const label =
    theme === "dark" ? "Passer en mode clair" : "Passer en mode sombre";
  return (
    <button
      type="button"
      className={"theme-toggle " + className}
      onClick={toggle}
      aria-label={label}
      title={label}
    >
      {theme === "dark" ? <Sun size={18} /> : <Moon size={18} />}
    </button>
  );
}
