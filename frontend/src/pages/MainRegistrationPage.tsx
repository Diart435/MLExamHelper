import { useState, type FormEvent } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import AuthShell from '../components/AuthShell';;

const MainRegistrationPage = () => {
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [showConfirmPassword, setShowConfirmPassword] = useState(false);
  const [isLoading, setIsLoading] = useState(false);

  const navigate = useNavigate();

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();

    if (!email.trim()) {
      alert('Пожалуйста, заполните почту!');
      return;
    }

    if (password !== confirmPassword) {
      alert('Пароли не совпадают!');
      return;
    }

    if (password.length < 8) {
      alert('Пароль должен содержать минимум 8 символов.');
      return;
    }

    setIsLoading(true);
    try {
      // Сохраняем данные для второго шага (бэкенд проверит уникальность почты там)
      sessionStorage.setItem('pendingEmail', email.trim());
      sessionStorage.setItem('pendingPassword', password);
      
      navigate('/register');
    } catch (error) {
      console.error('Ошибка при подготовке регистрации:', error);
      alert('Ошибка. Попробуйте снова.');
    } finally {
      setIsLoading(false);
    }
  };

  return (
    <AuthShell>
      <main className="auth-main">
        <section className="auth-card">
        <form className="auth-form" onSubmit={handleSubmit}>
          <h1 className="auth-title">Регистрация</h1>

          <div className="auth-field">
            <span className="auth-label">Почта</span>
            <div className="auth-box">
              <input
                className="auth-input"
                type="email"
                placeholder="пример@gmail.com"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                required
                disabled={isLoading}
              />
            </div>
          </div>

          <div className="auth-field">
            <span className="auth-label">Пароль</span>
            <div className="auth-box">
              <input
                className="auth-input"
                type={showPassword ? 'text' : 'password'}
                placeholder="введите ваш пароль"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                required
                disabled={isLoading}
              />
              <button
                type="button"
                className="auth-eye"
                onClick={() => setShowPassword(!showPassword)}
                disabled={isLoading}
                aria-label={showPassword ? 'Скрыть пароль' : 'Показать пароль'}
              >
                <span className="auth-eye__icon" />
              </button>
            </div>
          </div>

          <div className="auth-field">
            <span className="auth-label">Подтвердите пароль</span>
            <div className="auth-box">
              <input
                className="auth-input"
                type={showConfirmPassword ? 'text' : 'password'}
                placeholder="повторите пароль"
                value={confirmPassword}
                onChange={(e) => setConfirmPassword(e.target.value)}
                required
                disabled={isLoading}
              />
              <button
                type="button"
                className="auth-eye"
                onClick={() => setShowConfirmPassword(!showConfirmPassword)}
                disabled={isLoading}
                aria-label={showConfirmPassword ? 'Скрыть пароль' : 'Показать пароль'}
              >
                <span className="auth-eye__icon" />
              </button>
            </div>
          </div>

          <button type="submit" className="auth-btn auth-btn--primary" disabled={isLoading}>
            {isLoading ? 'Загрузка...' : 'Далее'}
          </button>

          <div className="auth-steps">
            <span className="auth-step is-active" />
            <Link to="/register" className="auth-step" title="Перейти к шагу 2" />
          </div>

          <div className="auth-footer">
            <span className="auth-footer__line" />
            <span className="auth-footer__text">Уже есть аккаунт?</span>
            <Link to="/login" className="auth-footer__link">Войти</Link>
            <span className="auth-footer__line" />
          </div>
        </form>
        </section>
      </main>
    </AuthShell>
  );
};

export default MainRegistrationPage;