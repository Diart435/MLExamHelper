import { useState, type FormEvent } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { useAuthStore } from '../store/authStore';
import { initiateVkLogin } from '../api/vkAuth';
import AuthShell from '../components/AuthShell';;

const LoginPage = () => {
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [isLoading, setIsLoading] = useState(false);

  // 1. Берём функцию login из стора вместо старой setToken
  const login = useAuthStore((state) => state.login);
  const navigate = useNavigate();

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setIsLoading(true);

    try {
      // 2. Делаем реальный запрос к API через store
      await login(email, password);
      
      // 3. Если успешно, перенаправляем пользователя
      navigate('/courses'); 
    } catch (error: any) {
      // 4. Обрабатываем ошибки (например, неверный пароль или ошибка сети)
      console.error('Ошибка при входе:', error);
      
      // Пытаемся достать сообщение об ошибке от бэкенда, иначе показываем стандартное
      const errorMessage = error.response?.data?.message || 'Неверная почта или пароль. Попробуйте снова.';
      alert(errorMessage);
    } finally {
      // 5. Снимаем блокировку кнопки в любом случае (успех или ошибка)
      setIsLoading(false);
    }
  };

  return (
    <AuthShell>
      <main className="auth-main">
        <section className="auth-card">
        <form className="auth-form" onSubmit={handleSubmit}>
          <h1 className="auth-title">Авторизация</h1>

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
            <span className="auth-label">Введите пароль</span>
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

          <button type="submit" className="auth-btn auth-btn--primary" disabled={isLoading}>
            {isLoading ? 'Вход...' : 'Войти'}
          </button>

          <button
            type="button"
            className="auth-btn auth-btn--vk"
            onClick={initiateVkLogin}
            disabled={isLoading}
          >
            Войти через VK ID
          </button>

          <div className="auth-footer">
            <span className="auth-footer__line" />
            <span className="auth-footer__text">Нет аккаунта?</span>
            <Link to="/main-register" className="auth-footer__link">Регистрация</Link>
            <span className="auth-footer__line" />
          </div>
        </form>
        </section>
      </main>
    </AuthShell>
  );
};

export default LoginPage;