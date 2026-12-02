import { Link, Outlet, useOutletContext } from 'react-router-dom';
import type { ThemePreferences } from '../../app/ThemeLayout';

export function PublicLayout() {
  const { theme, setTheme } = useOutletContext<ThemePreferences>();
  const light = theme === 'light';

  return (
    <div className={light ? 'public-site light-theme' : 'public-site'}>
      <header className="public-header">
        <div className="public-bar public-container">
          <Link className="brand" to="/" aria-label="RZT Lyrics, главная">
            <span className="brand-mark">RZT</span> <span className="brand-label">Lyrics</span>
          </Link>
          <div className="actions public-actions">
            <button type="button" className="button button-quiet" onClick={() => setTheme(light ? 'dark' : 'light')}>
              {light ? 'Тёмная тема' : 'Светлая тема'}
            </button>
            <nav className="actions" aria-label="Аккаунт">
              <Link className="button button-quiet" to="/login">Войти</Link>
              <Link className="button button-primary" to="/register">Регистрация</Link>
            </nav>
          </div>
        </div>
      </header>
      <Outlet />
    </div>
  );
}
