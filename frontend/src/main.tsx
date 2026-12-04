import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { Link, RouterProvider, createBrowserRouter } from 'react-router-dom';
import { App } from './app/App';
import { ThemeLayout } from './app/ThemeLayout';
import { AccountPage } from './features/account/AccountPage';
import { accountAction, CABINET_SETTINGS_PATH, logoutAction, requireAccount } from './features/account/routes';
import { EditorPage } from './features/editor/EditorPage';
import { LandingPage } from './features/landing/LandingPage';
import { PublicLayout } from './features/landing/PublicLayout';
import { ResultPage } from './features/render/ResultPage';
import { RenderSettingsPage } from './features/render/RenderSettingsPage';
import { ProjectTrackPage } from './features/upload/ProjectTrackPage';
import { UploadPage } from './features/upload/UploadPage';
import { getProject } from './shared/api/projects';
import './shared/styles.css';
import './features/landing/public.css';

const root = document.getElementById('root');
if (!root) throw new Error('Не найден корневой элемент приложения.');

const router = createBrowserRouter([{
  element: <ThemeLayout />,
  children: [
    {
      element: <PublicLayout />,
      children: [
        { index: true, element: <LandingPage /> },
        { path: 'login', element: <AccountPage key="login" mode="login" />, action: accountAction('login') },
        { path: 'register', element: <AccountPage key="register" mode="register" />, action: accountAction('register') },
        { path: '*', element: <main className="public-container page-heading"><h1>Страница не найдена</h1><Link className="button" to="/">На главную</Link></main> },
      ],
    },
    {
      element: <App />,
      loader: requireAccount,
      shouldRevalidate: () => true,
      errorElement: <main className="light-theme account-main"><section className="panel account-card"><h1>Кабинет недоступен</h1><p>Попробуйте открыть его снова чуть позже.</p><Link className="button" to="/">На главную</Link></section></main>,
      children: [
        { path: 'cabinet', element: <UploadPage /> },
        { path: CABINET_SETTINGS_PATH, element: <RenderSettingsPage /> },
        {
          path: 'projects/:id/track', element: <ProjectTrackPage />,
          loader: ({ params, request }) => getProject(params.id ?? '', request.signal),
        },
        { path: 'projects/:id/edit', element: <EditorPage /> },
        { path: 'projects/:id/result', element: <ResultPage /> },
        { path: 'projects/:id/settings', element: <RenderSettingsPage /> },
      ],
    },
    { path: 'logout', element: <Link to="/">На главную</Link>, action: logoutAction },
  ],
}]);

createRoot(root).render(
  <StrictMode>
    <RouterProvider router={router} />
  </StrictMode>,
);
