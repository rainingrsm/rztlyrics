import { useState } from 'react';
import { Outlet } from 'react-router-dom';

type Theme = 'light' | 'dark';

export interface ThemePreferences {
  theme: Theme | undefined;
  setTheme: (theme: Theme) => void;
}

const themeKey = 'rzt-theme';

function readTheme(): Theme | undefined {
  try {
    const saved = localStorage.getItem(themeKey);
    return saved === 'light' || saved === 'dark' ? saved : undefined;
  } catch {
    return undefined;
  }
}

export function ThemeLayout() {
  const [theme, applyTheme] = useState(readTheme);

  function setTheme(next: Theme) {
    applyTheme(next);
    try {
      localStorage.setItem(themeKey, next);
    } catch {
      // Keep the selection for this visit if the browser blocks storage.
    }
  }

  return <Outlet context={{ theme, setTheme } satisfies ThemePreferences} />;
}
