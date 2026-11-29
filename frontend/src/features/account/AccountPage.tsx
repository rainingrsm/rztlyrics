import { Form, Link, useActionData, useLocation, useNavigation } from 'react-router-dom';
import { LOGIN_PASSWORD_MAX_LENGTH, PASSWORD_MIN_LENGTH, REGISTER_PASSWORD_MAX_LENGTH } from './routes';

export function AccountPage({ mode }: { mode: 'login' | 'register' }) {
  const isRegister = mode === 'register';
  const { pathname, search } = useLocation();
  const error = useActionData() as { error?: string } | undefined;
  const navigation = useNavigation();
  const pending = navigation.state !== 'idle';
  // An HTML input counts UTF-16 units, so allow two units per character here.
  const passwordInputLimit = 2 * (isRegister ? REGISTER_PASSWORD_MAX_LENGTH : LOGIN_PASSWORD_MAX_LENGTH);

  return (
    <main className="account-main">
      <section className="account-card panel" aria-labelledby="account-title">
        <h1 id="account-title">{isRegister ? 'Создать аккаунт' : 'Войти в кабинет'}</h1>
        <p className="muted">{isRegister ? 'Придумайте логин и пароль.' : 'Введите логин и пароль.'}</p>
        <Form method="post" action={pathname + search} className="account-form" aria-busy={pending}>
          <label htmlFor="account-username">Логин</label>
          <input id="account-username" name="username" autoComplete="username" required
            minLength={3} maxLength={32} autoCapitalize="none" spellCheck={false} />
          <label htmlFor="account-password">Пароль</label>
          <input id="account-password" name="password" type="password" required
            minLength={PASSWORD_MIN_LENGTH} maxLength={passwordInputLimit}
            autoComplete={isRegister ? 'new-password' : 'current-password'}
            aria-describedby={isRegister ? 'password-hint' : undefined} />
          {isRegister && <p className="muted account-hint" id="password-hint">От {PASSWORD_MIN_LENGTH} до {REGISTER_PASSWORD_MAX_LENGTH} символов.</p>}
          {error?.error && <p className="field-error" role="alert">{error.error}</p>}
          <button type="submit" className="button button-primary" disabled={pending}>
            {pending ? 'Подождите…' : isRegister ? 'Зарегистрироваться' : 'Войти'}
          </button>
        </Form>
        <p className="account-switch">
          {isRegister ? 'Уже есть аккаунт? ' : 'Ещё нет аккаунта? '}
          <Link to={`${isRegister ? '/login' : '/register'}${search}`}>{isRegister ? 'Войти' : 'Зарегистрироваться'}</Link>
        </p>
      </section>
    </main>
  );
}
