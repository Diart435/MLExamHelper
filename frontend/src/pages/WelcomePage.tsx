import { Link } from 'react-router-dom';
import AuthShell from '../components/AuthShell';

import pattern from './assets/pattern.png';
import planetGreen from './assets/icon-planet-green.png';
import clipBlack from './assets/icon-clip-black.png';
import planetPurple from './assets/icon-planet-purple.png';
import hatPurple from './assets/icon-hat-purple.png';

const WelcomePage = () => {
  return (
    <AuthShell
      welcome
      actions={
        <>
          <Link to="/login" className="auth-header__btn">Вход</Link>
          <Link to="/main-register" className="auth-header__btn">Регистрация</Link>
        </>
      }
    >
      <main className="welcome-hero">
        <div className="welcome-text">
          <h1 className="welcome-title">
            АССИСТЕНТ
            <br />
            ДЛЯ УЧЁБЫ
          </h1>
          <p className="welcome-desc">
            Сайт для подготовки к экзаменам с помощью ИИ-помощника — это
            образовательная платформа, которая помогает студенту эффективно
            изучать учебные материалы. Пользователь может загружать лекции,
            презентации и методички, а ИИ анализирует их и составляет
            персональный план подготовки. ИИ-помощник отвечает на вопросы,
            объясняет сложные темы и создаёт тесты и практические задания.
            Система позволяет отслеживать прогресс и выявлять темы, которым
            требуется дополнительное внимание.
          </p>
        </div>

        <div className="welcome-art" aria-hidden="true">
          <img src={pattern} alt="" className="welcome-art__pattern" />
          <img src={hatPurple} alt="" className="welcome-art__icon welcome-art__icon--hat" />
          <img src={planetPurple} alt="" className="welcome-art__icon welcome-art__icon--planet" />
          <img src={planetGreen} alt="" className="welcome-art__icon welcome-art__icon--green" />
          <img src={clipBlack} alt="" className="welcome-art__icon welcome-art__icon--clip" />
        </div>
      </main>
    </AuthShell>
  );
};

export default WelcomePage;
