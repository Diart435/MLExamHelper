# Onboarding нового разработчика

Цель первого дня — понять основной сценарий, поднять рабочее окружение и пройти путь:

```text
регистрация → курс → PDF/DOCX → обработанный материал → AI-тест → попытка → результат
```

Документ описывает фактический `master`. Если шаг невозможно воспроизвести из репозитория, это отмечено `[уточнить]`, а не заменено выдуманной командой.

## 1. Что читать в первую очередь

1. [README.md](README.md) — продукт, архитектура и запуск.
2. [api-docs.md](api-docs.md) — реальные endpoint'ы и DTO.
3. [CONTRIBUTING.md](CONTRIBUTING.md) — ветки, проверки и PR.
4. [TROUBLESHOOTING.md](TROUBLESHOOTING.md) — типовые проблемы.
5. [GitHub Wiki](https://github.com/Diart435/MLExamHelper/wiki) — продуктовый и проектный контекст.

Важно: часть Wiki относится к более раннему состоянию проекта. При конфликте сначала сверяйтесь с текущими контроллерами, DTO, `docker-compose.yml` и миграциями.

## 2. Подготовить машину

Установите:

- Git;
- Docker Engine с Docker Compose v2;
- Java 21;
- Node.js 20;
- Python 3.12;
- редактор/IDE на ваш выбор.

Проверка:

```bash
git --version
docker --version
docker compose version
java -version
node --version
npm --version
python3.12 --version
```

Для backend-тестов с Testcontainers Docker должен быть запущен.

Для реальной генерации нужен ключ LLM-провайдера. Не просите и не пересылайте чужой production-ключ в открытом чате; порядок выдачи личных dev-ключей `[уточнить]`.

## 3. Получить код

```bash
git clone https://github.com/Diart435/MLExamHelper.git
cd MLExamHelper
git switch master
git pull --ff-only origin master
```

Структура:

| Каталог | Что там искать |
| --- | --- |
| `backend/` | REST API, безопасность, БД, Redis producer/consumer |
| `frontend/` | React SPA и production nginx |
| `ml/` | Redis Streams worker, RAG, генерация и проверка |
| `tests/` | API smoke/regression и Playwright-сценарии |
| `.github/workflows/` | Тесты backend и self-hosted deploy |

## 4. Понять архитектуру за 15 минут

```text
Browser
  → nginx/frontend
  → Spring Boot backend
      → PostgreSQL + pgvector
      → SeaweedFS S3
      → Redis Streams
          → Python ML worker
              → PostgreSQL / S3 / LLM
```

Запомните четыре важных свойства:

1. Публичный API начинается с `/api`, без `/api/v1`.
2. ML не имеет HTTP API: это фоновый Redis Streams consumer.
3. Генерация и проверка асинхронны: `CREATING`, `CREATED`, `ERROR`, затем `processing`, `finished`.
4. Access JWT передаётся через Bearer, refresh — через HttpOnly-cookie.

## 5. Настроить окружение

```bash
cp .env.example .env
```

Заполните как минимум:

```dotenv
POSTGRES_USER=<local-user>
POSTGRES_PASSWORD=<local-password>
POSTGRES_DB=exam_helper_db
S3_ACCESS_KEY=<local-s3-access>
S3_SECRET_KEY=<local-s3-secret>
S3_SIGNING_KEY=<random-signing-key>
OPENROUTER_API_KEY=<personal-llm-key>
CORS=https://qaizzy.localhost.cc
S3_EXTERNAL_URL=https://files.qaizzy.localhost.cc
```

Не копируйте эти значения в Git.

Дополнительные LLM-настройки и VK ID описаны в README.

Перед любым неизолированным запуском задайте собственный сильный JWT-секрет. Текущий Compose не передаёт `APP_JWT_SECRET`; это известный release risk.

## 6. Выбрать способ запуска

### Вариант A. Существующий production-стенд

Если maintainer выдал доступ к стенду, можно сначала изучить пользовательский сценарий на нём, а локально запускать только нужный компонент.

Адреса проекта:

- приложение: <https://qaizzy.localhost.cc>;
- Swagger: <https://qaizzy.localhost.cc/swagger-ui/index.html>;
- OpenAPI: <https://qaizzy.localhost.cc/v3/api-docs>.

Доступность стенда и правила использования `[уточнить]`. Не проводите на нём нагрузочные или разрушительные проверки без согласования.

### Вариант B. Полный Docker Compose локально

Текущий Compose нельзя считать готовым localhost-профилем:

- nginx ожидает TLS-сертификаты;
- домены заданы как `qaizzy.localhost.cc` и `files.qaizzy.localhost.cc`;
- Certbot-тома используют абсолютные пути `/home/user1/ml-exam-helper/...`;
- браузеру нужен доступный `S3_EXTERNAL_URL`.

Потребуется отдельная локальная конфигурация:

1. HTTP nginx без SSL;
2. frontend, например, на `localhost:8080`;
3. проброс S3 или локальный files-host;
4. `CORS` с локальным origin;
5. локальный `S3_EXTERNAL_URL`;
6. отключение/удаление Certbot из локального запуска.

Готовые `docker-compose.local.yml` и `nginx.local.conf` в репозитории отсутствуют — `[уточнить]`. Не изменяйте production-файлы без необходимости.

После подготовки local-конфигурации:

```bash
docker compose up -d --build
docker compose ps
```

### Вариант C. Только frontend

Если API доступен отдельно:

```bash
cd frontend
npm ci
printf 'VITE_API_URL=<backend-origin>/api\n' > .env.local
npm run dev
```

Для локального backend без Docker-профиля обычно:

```dotenv
VITE_API_URL=http://localhost:8080/api
```

Откройте `http://localhost:5173`.

Backend должен разрешить origin `http://localhost:5173` в CORS.

### Вариант D. Только ML-тесты

```bash
cd ml
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
python -m pytest -q -m "not integration and not llm and not network"
```

Этот вариант не требует поднимать весь продукт и позволяет начать с ML-контрактов.

## 7. Проверить backend

В Docker-профиле backend слушает порт `8000`.

```bash
docker compose ps
docker compose logs --tail=100 backend
docker compose exec backend \
  curl -f http://localhost:8000/actuator/health/readiness
```

Для локального запуска без Docker:

```bash
cd backend
./mvnw spring-boot:run
```

По умолчанию Spring Boot использует `8080`.

Проверка Swagger локально зависит от выбранного способа:

- напрямую: `http://localhost:8080/swagger-ui/index.html`;
- в Compose через nginx: `http://<local-frontend>/swagger-ui/index.html`.

Если Swagger недоступен, смотрите [TROUBLESHOOTING.md](TROUBLESHOOTING.md).

## 8. Пройти happy path

Используйте новый тестовый аккаунт. Готовые тестовые credentials в документацию не включены.

### 8.1. Регистрация

1. Откройте приложение.
2. Зарегистрируйтесь с email и паролем 8–20 символов.
3. Убедитесь, что открылся защищённый раздел.

Если маршрут после регистрации неожиданный, проверьте версию: PR #114 входит в `v1.0.0` и меняет этот маршрут.

### 8.2. Курс

1. Создайте курс, например «Базы данных».
2. Откройте его.
3. Проверьте, что курс виден только в текущем аккаунте.

### 8.3. Материал

1. Подготовьте небольшой PDF или DOCX с текстовым слоем.
2. Загрузите файл до 50 МБ.
3. Дождитесь статуса `READY`.
4. При `ERROR` проверьте логи backend и ML.

Не используйте приватные документы реальных людей.

### 8.4. Тест

1. Выберите обработанный материал.
2. Укажите название и сложность.
3. Создайте тест.
4. Дождитесь `CREATED`.

Пока тест имеет `CREATING`, вопросы ещё недоступны. При `ERROR` создайте диагностический отчёт по troubleshooting, не делайте массовые повторные запросы.

### 8.5. Попытка

1. Откройте тест.
2. Ответьте на вопросы.
3. Завершите попытку один раз.
4. Дождитесь результата.
5. Откройте разбор и проверьте оценку, процент и feedback.

Повторный/параллельный submit может создать дубли — известный RACE-01.

## 9. Запустить базовые проверки

Backend:

```bash
cd backend
./mvnw clean test
```

Frontend:

```bash
cd frontend
npm run lint
npm run build
```

ML:

```bash
cd ml
python -m pytest -q -m "not integration and not llm and not network"
```

Если тесты требуют внешние сервисы, зафиксируйте, какие группы запущены, а какие пропущены.

## 10. Первый рабочий workflow

```text
issue
  → уточнение AC/DoD
  → ветка от master
  → код + тесты + документация
  → локальные проверки
  → Pull Request
  → review
  → merge в master
  → GitHub Actions
  → self-hosted deploy
```

В Wiki упоминается staging, но текущий workflow не задаёт environment. Фактическое назначение сервера и наличие staging `[уточнить]`. Не обещайте автоматический staging-deploy только на основании старого описания.

## 11. Куда задавать вопросы

- эксплуатационная ошибка — сначала [TROUBLESHOOTING.md](TROUBLESHOOTING.md);
- продуктовая логика — Wiki и существующие issues;
- API — Swagger, контроллеры и [api-docs.md](api-docs.md);
- новый дефект — GitHub issue с шагами воспроизведения;
- уязвимость — приватный канал из [SECURITY.md](SECURITY.md), не публичный issue;
- контакт дежурного/maintainer и SLA ответа `[уточнить]`.

## 12. Критерий «первый день готов»

- [ ] Репозиторий склонирован, выбранная среда запуска понятна.
- [ ] Секреты хранятся локально и не попали в Git.
- [ ] Backend health и Swagger проверены или блокер оформлен.
- [ ] Frontend открывается и подключается к API.
- [ ] Пройдены регистрация, курс, материал, тест и результат либо конкретный блокер зафиксирован.
- [ ] Запущены базовые проверки хотя бы одного компонента.
- [ ] Понятен путь issue → ветка → PR → merge → deploy.
- [ ] Создана первая небольшая задача или документирован найденный дефект.

Если happy path не завершён из-за отсутствия local-конфигурации или LLM-ключа, это не нужно маскировать: создайте задачу с конкретным блокером и ссылкой на `[уточнить]` из этого документа.
