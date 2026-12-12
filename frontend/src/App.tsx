import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom';
import { type ReactNode, useEffect } from 'react';
import { useAuthStore } from './store/authStore';
import CabinetLayout from './components/CabinetLayout';

import LoginPage from './pages/LoginPage';
import RegisterPage from './pages/RegisterPage';
import MainRegistrationPage from './pages/MainRegistrationPage';
import MainPage from './pages/MainPage';
import SettingsPage from './pages/SettingsPage';
import CoursesPage from './pages/CoursesPage';
import MaterialsPage from './pages/MaterialsPage';
import TestsPage from './pages/TestsPage';
import ResultsPage from './pages/ResultsPage';
import AnalyticsPage from './pages/AnalyticsPage';
import WelcomePage from './pages/WelcomePage';
import CreateTestPage from './pages/CreateTestPage';
import VkCallbackPage from './pages/VkCallbackPage';
import TestQuestionPage from './pages/TestQuestionPage';
import TestReviewPage from './pages/TestReviewPage';

const ProtectedRoute = ({ children }: { children: ReactNode }) => {
  const isAuthenticated = useAuthStore((state) => state.isAuthenticated);
  const isInitialized = useAuthStore((state) => state.isInitialized);
  const checkAuth = useAuthStore((state) => state.checkAuth); // ← Берём checkAuth здесь

  // ← Вызываем checkAuth ПРЯМО ЗДЕСЬ, при каждом рендере ProtectedRoute
  useEffect(() => {
    if (!isInitialized) {
      checkAuth();
    }
  }, [isInitialized, checkAuth]);

  // Пока не инициализировано — показываем лоадер
  if (!isInitialized) {
    return (
      <div style={{ 
        display: 'flex', 
        alignItems: 'center', 
        justifyContent: 'center', 
        height: 'var(--stage-h)',
        fontFamily: 'Poppins, sans-serif',
        fontSize: '18px',
        color: '#707071'
      }}>
        Загрузка профиля...
      </div>
    );
  }

  // После инициализации — проверяем авторизацию
  if (!isAuthenticated) {
    return <Navigate to="/login" replace />;
  }
  
  return <>{children}</>;
};

function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route path="/login" element={<LoginPage />} />
        <Route path="/main-register" element={<MainRegistrationPage />} />
        <Route path="/register" element={<RegisterPage />} />
        <Route path="/welcome" element={<WelcomePage />} />
        <Route path="/auth/vk/callback" element={<VkCallbackPage />} />
        
        <Route element={<ProtectedRoute><CabinetLayout /></ProtectedRoute>}>
          <Route path="/menu" element={<MainPage />} />
          <Route path="/menu/settings" element={<SettingsPage />} />
          <Route path="/courses" element={<CoursesPage />} />
          <Route path="/materials" element={<MaterialsPage />} />
          <Route path="/courses/:courseId/materials" element={<MaterialsPage />} />
          <Route path="/tests" element={<TestsPage />} />
          <Route path="/tests/:testId/take" element={<TestQuestionPage />} />
          <Route path="/attempts/:attemptId/results" element={<ResultsPage />} />
          <Route path="/attempts/:attemptId/review" element={<TestReviewPage />} />

          <Route path="/analytics" element={<AnalyticsPage />} />
          <Route path="/courses/:courseId/tests/create" element={<CreateTestPage />}/>
        </Route>

        <Route path="/" element={<Navigate to="/WelcomePage" replace />} />
      </Routes>
    </BrowserRouter>
  );
}

export default App;