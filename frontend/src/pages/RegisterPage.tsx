import { useState, type FormEvent, useEffect } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { useAuthStore } from '../store/authStore';
import AuthShell from '../components/AuthShell';;

const RegisterPage = () => {
  const [firstName, setFirstName] = useState('');
  const [lastName, setLastName] = useState('');
  const [isLoading, setIsLoading] = useState(false);

  const navigate = useNavigate();
  // Берём функцию register из нашего обновлённого стора
  const register = useAuthStore((state) => state.register);

  // Защита: если пользователь открыл эту страницу напрямую без шага 1, возвращаем его назад
  useEffect(() => {
    if (!sessionStorage.getItem('pendingEmail')) {
      navigate('/main-register');
    }
  }, [navigate]);

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();

    if (!firstName.trim() || !lastName.trim()) {
      alert('Имя и фамилия обязательны для заполнения!');
      return;
    }

    setIsLoading(true);
    try {
      const email = sessionStorage.getItem('pendingEmail') || '';
      const password = sessionStorage.getItem('pendingPassword') || '';

      // 1. Делаем реальный запрос к API
      await register(email, password, firstName.trim(), lastName.trim());

      // 2. Очищаем временные данные
      sessionStorage.removeItem('pendingEmail');
      sessionStorage.removeItem('pendingPassword');

      // 3. Перенаправляем в личный кабинет (так как register уже авторизовал пользователя и сохранил токен)
      navigate('/menu');
      
    } catch (error: any) {
      console.error('Ошибка при регистрации:', error);
      // Пытаемся показать сообщение от бэкенда, иначе стандартное
      const errorMsg = error.response?.data?.message || 'Ошибка при создании аккаунта. Возможно, эта почта уже занята.';
      alert(errorMsg);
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
            <span className="auth-label">Ваше имя</span>
            <div className="auth-box">
              <input
                className="auth-input"
                type="text"
                placeholder="Иван"
                value={firstName}
                onChange={(e) => setFirstName(e.target.value)}
                required
                disabled={isLoading}
              />
            </div>
          </div>

          <div className="auth-field">
            <span className="auth-label">Ваша фамилия</span>
            <div className="auth-box">
              <input
                className="auth-input"
                type="text"
                placeholder="Иванов"
                value={lastName}
                onChange={(e) => setLastName(e.target.value)}
                required
                disabled={isLoading}
              />
            </div>
          </div>

          <button type="submit" className="auth-btn auth-btn--primary" disabled={isLoading}>
            {isLoading ? 'Создание...' : 'Создать аккаунт'}
          </button>

          <div className="auth-steps">
            <Link to="/main-register" className="auth-step" title="Вернуться к шагу 1" />
            <span className="auth-step is-active" />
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

export default RegisterPage;