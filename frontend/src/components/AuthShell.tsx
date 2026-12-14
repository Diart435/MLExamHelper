import { type ReactNode } from 'react';
import { useNavigate } from 'react-router-dom';
import '../pages/AuthPages.css';

/** Общий каркас страниц входа, регистрации и лендинга: фон, шапка, область контента. */
const AuthShell = ({
  children,
  actions,
  welcome = false,
}: {
  children: ReactNode;
  actions?: ReactNode;
  welcome?: boolean;
}) => {
  const navigate = useNavigate();
  return (
    <div className={`auth-page${welcome ? ' auth-page--welcome' : ''}`}>
      <div className="auth-decor" aria-hidden="true">
        <div className="auth-bolts" />
      </div>
      <header className="auth-header">
        <div className="auth-header__outer">
          <div className="auth-header__inner">
            <button type="button" className="auth-logo" onClick={() => navigate('/welcome')}>
              <span className="auth-logo__icon" />
              <span>ai-помощник</span>
            </button>
            {actions && <nav className="auth-header__actions">{actions}</nav>}
          </div>
        </div>
      </header>
      {children}
    </div>
  );
};

export default AuthShell;
