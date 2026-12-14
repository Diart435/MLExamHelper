import { useEffect, useState } from 'react';
import { Outlet, NavLink, useNavigate, useLocation, useParams } from 'react-router-dom';
import { useAuthStore } from '../store/authStore';
import { coursesApi } from '../api/courses';
import '../pages/MenuPage.css';

const CabinetLayout = () => {
  const location = useLocation();
  const { courseId } = useParams<{ courseId: string }>();
  const [courseTitle, setCourseTitle] = useState('');
  const [menuOpen, setMenuOpen] = useState(false);
  // на широком экране меню сворачивается кнопкой; выбор запоминаем
  const [collapsed, setCollapsed] = useState(() => localStorage.getItem('sidebarCollapsed') === '1');

  const toggleMenu = () => {
    if (window.matchMedia('(max-width: 900px)').matches) {
      setMenuOpen((v) => !v);
    } else {
      setCollapsed((v) => {
        localStorage.setItem('sidebarCollapsed', v ? '0' : '1');
        return !v;
      });
    }
  };

  // закрываем выезжающее меню при переходе на другую страницу
  useEffect(() => {
    setMenuOpen(false);
  }, [location.pathname]);
  const checkAuth = useAuthStore((state) => state.checkAuth);
  const logout = useAuthStore((state) => state.logout);
  const firstName = useAuthStore((state) => state.firstName) || 'Пользователь';
  const lastName = useAuthStore((state) => state.lastName) || '';
  const userRole = useAuthStore((state) => state.userRole) || 'Студент';

  const navigate = useNavigate();

  const fullName = `${firstName} ${lastName}`.trim();

  const getInitials = (name: string) => {
    if (!name) return 'П';
    const parts = name.trim().split(' ');
    if (parts.length >= 2) {
      return (parts[0][0] + parts[1][0]).toUpperCase();
    }
    return name.substring(0, 2).toUpperCase();
  };

  const userInitials = getInitials(fullName);

  useEffect(() => {
    checkAuth();
  }, [checkAuth]);

  const handleLogout = async () => {
    try {
      await logout();
    } catch (error) {
      console.error('Ошибка при выходе:', error);
    } finally {
      navigate('/login');
    }
  };

  const isCoursesPage = location.pathname === '/courses';
  const isTestsPage = location.pathname === '/tests';
  const isAnalyticsPage = location.pathname === '/analytics';
  const isCreateTestPage = location.pathname.includes('/tests/create');
  const materialsMatch = location.pathname.match(/^\/courses\/([^/]+)\/materials\/?$/);
  const isMaterialsRoute = location.pathname === '/materials' || location.pathname === '/materials/';
  const isMaterialsPage = Boolean(materialsMatch) || isMaterialsRoute;
  const materialsCourseId = materialsMatch?.[1];

  useEffect(() => {
    const id = isCreateTestPage ? courseId : materialsCourseId;
    if (!id) {
      setCourseTitle('');
      return;
    }
    coursesApi
      .getById(id)
      .then((course) => setCourseTitle(course.title))
      .catch(() => setCourseTitle(''));
  }, [isCreateTestPage, materialsCourseId, courseId]);

  const pageTitle = isCreateTestPage
    ? `Мои тесты${courseTitle ? ` - ${courseTitle}` : ''}`
    : isCoursesPage
      ? 'Курсы'
      : isTestsPage
        ? 'Мои тесты'
        : isMaterialsPage
          ? 'Материалы'
          : location.pathname.startsWith('/menu/settings')
            ? 'Настройки'
            : location.pathname.startsWith('/analytics')
              ? 'Мой прогресс'
              : location.pathname.endsWith('/take')
                ? 'Прохождение теста'
                : location.pathname.endsWith('/results')
                  ? 'Результат теста'
                  : location.pathname.endsWith('/review')
                    ? 'Разбор ошибок'
                    : '';

  return (
    <div className={`menu-page${collapsed ? ' menu-page--collapsed' : ''}`}>
      {menuOpen && (
        <div className="sidebar-overlay" onClick={() => setMenuOpen(false)} aria-hidden="true" />
      )}
      <div className="bg-circles-pattern" />

      <aside className={`sidebar-column v15_914${menuOpen ? ' is-open' : ''}`}>
        <div className="sidebar-header v15_916">
          <div className="logo-wrapper">
            <div className="ai-white-area">
              <div className="bump purple top-left" />
              <div className="bump green top-right" />

              <button className="ai-pill" type="button">
                <span className="ai-icon" />
                <span className="ai-text">ai-помощник</span>
              </button>

              <div className="bump purple bottom-left" />
              <div className="bump green bottom-right" />
            </div>
          </div>
        </div>

        <div className="user-profile-block v15_934">
          <div className="avatar-bg-circle" />
          <div className="avatar-circle v15_935">{userInitials}</div>
          <h2 className="user-name v15_940" title={fullName}>{fullName}</h2>
          <p className="user-role v15_939" title={userRole}>{userRole}</p>
        </div>

        <nav className="sidebar-menu">
          <NavLink
            to="/courses"
            end
            className={({ isActive }) =>
              `menu-item item-home v15_943${isActive ? ' menu-item-active' : ''}`
            }
          >
            <span className="icon-home" />
            Курсы
          </NavLink>
          <NavLink
            to="/materials"
            className={({ isActive }) =>
              `menu-item item-materials v15_944${isActive ? ' menu-item-active' : ''}`
            }
          >
            <span className="icon-notebook" />
            Материалы
          </NavLink>
          <NavLink
            to="/tests"
            className={({ isActive }) =>
              `menu-item item-tests v15_945${isActive ? ' menu-item-active' : ''}`
            }
          >
            <span className="icon-copy" />
            Мои тесты
          </NavLink>
          <NavLink
            to="/analytics"
            className={({ isActive }) =>
              `menu-item item-progress v15_946${isActive ? ' menu-item-active' : ''}`
            }
          >
            <span className="icon-bookmark" />
            Мой прогресс
          </NavLink>
        </nav>

        <div className="settings-block v15_959">
          <div className="settings-wrapper">
            <div className="settings-white-area">
              <div className="bump green top-left" />
              <div className="bump green top-right" />

              <NavLink
                to="/menu/settings"
                className={({ isActive }) =>
                  `settings-pill v15_961${isActive ? ' menu-item-active' : ''}`
                }
              >
                <span className="icon-sun" />
                Настройки
              </NavLink>

              <div className="bump green bottom-left" />
              <div className="bump green bottom-right" />
            </div>
          </div>
        </div>
      </aside>

      <div className="main-content-area v15_913">
        <div className="cabinet-topbar">
          <button
            type="button"
            className="menu-toggle"
            aria-label="Свернуть или развернуть меню"
            aria-expanded={!collapsed || menuOpen}
            onClick={toggleMenu}
          >
            <span />
            <span />
            <span />
          </button>
          <h1 className="cabinet-topbar-title">{pageTitle}</h1>
          <button className="logout-btn" onClick={handleLogout}>
            Выйти
          </button>
        </div>

        {isCoursesPage && (
          <div className="courses-header-box">
            <h1 className="courses-title">Курсы</h1>
            <p className="courses-subtitle">
              Загружайте материалы и готовьтесь к сессии по каждому предмету
            </p>
          </div>
        )}

        {isTestsPage && (
          <div className="tests-header-box">
            <h1 className="tests-title">Мои тесты</h1>
            <p className="tests-subtitle">Все тесты по всем курсам</p>
          </div>
        )}

        {isMaterialsPage && (
          <div className="courses-header-box">
            <h1 className="courses-title">Материалы</h1>
            <p className="courses-subtitle">
              {materialsCourseId
                ? (courseTitle ? `Курс «${courseTitle}»` : 'Учебные материалы курса')
                : 'Все материалы'}
            </p>
          </div>
        )}

        {isAnalyticsPage && (
          <div className="tests-header-box">
            <h1 className="tests-title">Мой прогресс</h1>
            <p className="tests-subtitle">Все курсы</p>
          </div>
        )}

        {isCreateTestPage && (
          <div className="tests-header-box">
            <h1 className="tests-title">Мои тесты - {courseTitle}</h1>
            <p className="tests-subtitle">Создание теста</p>
          </div>
        )}

        <div
        className={`cabinet-outlet${
          isCoursesPage || isMaterialsPage ? ' cabinet-outlet--courses' : ''
        }${isTestsPage || isCreateTestPage ? ' cabinet-outlet--tests' : ''}${
          isAnalyticsPage ? ' cabinet-outlet--analytics' : ''
        }`}
      >
        <Outlet />
      </div>
      </div>
    </div>
  );
};

export default CabinetLayout;
