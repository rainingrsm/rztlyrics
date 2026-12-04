import { useState } from 'react';
import { Outlet } from 'react-router-dom';

type Theme = 'light' | 'dark';

export interface ThemePreferences {
  theme: Theme;
  setTheme: (theme: Theme) => void;
}

const themeKey = 'rzt-theme';

function readTheme(): Theme {
  try {
    return localStorage.getItem(themeKey) === 'dark' ? 'dark' : 'light';
  } catch {
    return 'light';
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
