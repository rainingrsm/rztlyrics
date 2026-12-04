import { Link, Outlet, matchPath, useFetcher, useLoaderData, useLocation, useOutletContext } from 'react-router-dom';
import { CABINET_PATH, CABINET_SETTINGS_PATH, requireAccount } from '../features/account/routes';
import type { ThemePreferences } from './ThemeLayout';

export function App() {
  const { pathname } = useLocation();
  const { username } = useLoaderData<typeof requireAccount>();
  const account = useFetcher<{ error?: string }>();
  const { theme, setTheme } = useOutletContext<ThemePreferences>();
  const light = theme === 'light';
  const project = matchPath('/projects/:id/:stage', pathname);
  const projectPath = project?.params.id ? `/projects/${encodeURIComponent(project.params.id)}` : null;
  const settingsPath = projectPath ? `${projectPath}/settings` : CABINET_SETTINGS_PATH;
  const stage = project?.params.stage ?? (pathname === settingsPath ? 'settings' : 'track');

  return (
    <div className={light ? 'app-shell light-theme' : 'app-shell'}>
      <header className="project-sidebar">
        <div className="sidebar-inner">
          <Link className="brand" to={CABINET_PATH} aria-label="RZT Lyrics, кабинет">
            <span className="brand-mark">RZT</span> <span className="brand-label">Lyrics</span>
          </Link>
          <ol className="project-steps" aria-label="Этапы проекта">
            <li aria-current={stage === 'track' ? 'step' : undefined}>
              {stage === 'track' ? 'Трек' : <Link to={projectPath ? `${projectPath}/track` : CABINET_PATH}>Трек</Link>}
            </li>
            <li aria-current={stage === 'edit' ? 'step' : undefined}>
              {projectPath && stage !== 'edit' ? <Link to={`${projectPath}/edit`}>Тайминги</Link> : 'Тайминги'}
            </li>
            <li aria-current={stage === 'settings' ? 'step' : undefined}>
              {stage === 'settings' ? 'Настройки' : <Link to={settingsPath}>Настройки</Link>}
            </li>
          </ol>
          <div className="sidebar-tools">
            <p className="sidebar-username" title={username}>{username}</p>
            <button type="button" className="button button-quiet" onClick={() => setTheme(light ? 'dark' : 'light')}>
              {light ? 'Тёмная тема' : 'Светлая тема'}
            </button>
            <account.Form action="/logout" method="post">
              <button type="submit" className="button button-quiet" disabled={account.state !== 'idle'}>Выйти</button>
            </account.Form>
            {account.data?.error && <p className="field-error" role="alert">{account.data.error}</p>}
          </div>
        </div>
      </header>
      <main className="workspace"><Outlet /></main>
    </div>
  );
}
