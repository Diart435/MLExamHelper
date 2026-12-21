# MLExamHelper
**AI Exam Assistant — веб-приложение для самостоятельной подготовки студентов к экзаменам по собственным учебным материалам.**
MLExamHelper связывает учебный цикл в одном приватном пространстве: курс → материал → AI-тест → результат → прогресс. Вместо ручного составления вопросов студент загружает конспект, получает тест по его содержимому, проходит его и видит измеримый результат.
[![CI/CD](https://github.com/Diart435/MLExamHelper/actions/workflows/cicd.yml/badge.svg?branch=master)](https://github.com/Diart435/MLExamHelper/actions/workflows/cicd.yml)
[![Java 21](https://img.shields.io/badge/Java-21-ED8B00?logo=openjdk&logoColor=white)](https://github.com/Diart435/MLExamHelper/tree/master/backend)
[![React 19](https://img.shields.io/badge/React-19-149ECA?logo=react&logoColor=white)](https://github.com/Diart435/MLExamHelper/tree/master/frontend)
[![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)](https://github.com/Diart435/MLExamHelper/tree/master/ml)
[![Docker Compose](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)](https://github.com/Diart435/MLExamHelper/blob/master/docker-compose.yml)
[Открыть приложение](https://qaizzy.localhost.cc) · [Swagger UI](https://qaizzy.localhost.cc/swagger-ui/index.html) · [Issues](https://github.com/Diart435/MLExamHelper/issues) · [Wiki](https://github.com/Diart435/MLExamHelper/wiki)
> Документ описывает ветку `master` и тег `v1.0.0`. Каталог `docs/` и файл `docs/05-api/openapi.yaml` в репозитории отсутствуют; `docs/` также перечислен в `.gitignore`. Источники этого описания: исходный код, миграции, Docker-конфигурация, GitHub Wiki, issues и pull requests. Неподтверждённые сведения отмечены `[уточнить]`.

## Быстрый старт

**Нужно:** Docker Engine с Docker Compose v2, Git, ключ LLM-провайдера (по умолчанию RouterAI), TLS-сертификат для домена. Текущая конфигурация рассчитана на production-сервер: домен `qaizzy.localhost.cc` и пути к сертификатам заданы в `frontend/nginx.conf` и `docker-compose.yml` — для другого сервера их нужно изменить (см. «Запуск через Docker Compose»).

**Уже развёрнутый стенд:** <https://qaizzy.localhost.cc> — можно проверить продукт без запуска. Демо-аккаунты выдаются команде/PO, пароли в репозитории не публикуются.

```bash
git clone https://github.com/Diart435/MLExamHelper.git
cd MLExamHelper
cp .env.example .env          # заполнить переменные (таблица ниже)
docker compose up -d --build
docker compose ps             # все контейнеры должны быть healthy
```

**Проверка, что всё работает:**

```bash
docker compose exec backend curl -f http://localhost:8000/actuator/health/readiness
```

Затем открыть <https://qaizzy.localhost.cc> — должна появиться страница входа; API-документация: <https://qaizzy.localhost.cc/swagger-ui/index.html>. Вход — тестовым аккаунтом от команды.

## Для кого
Основной пользователь MVP — **студент вуза или колледжа**, который самостоятельно готовится к занятиям, зачётам и экзаменам.
Портрет пилотного пользователя из продуктовой документации:
- возрастная гипотеза — 17–25 лет;
- уже имеет конспекты, методички и другие учебные файлы;
- готовится к сессии или закрепляет материал в течение семестра;
- хочет быстро понять, что уже знает, а что стоит повторить;
- ценит скорость, минимум настроек и видимый результат.
### Основные пользовательские задачи

| Ситуация | Задача студента | Результат в MLExamHelper |
| --- | --- | --- |
| Перед экзаменом | Проверить знание конкретной темы | Тест по загруженному конспекту и итоговая оценка |
| После лекции | Сразу закрепить материал | Курс, материал и новый тест |
| В течение семестра | Разложить документы по дисциплинам | Личная структура курсов и материалов |
| При повторной подготовке | Увидеть динамику и слабые места | История попыток, процент и аналитика |
### Кому MVP не подходит
- преподавателям и методистам — нет отдельной роли, назначения работ и проверки преподавателем;
- группам и командам — нет совместной работы и публикации материалов;
- пользователям, у которых есть только сканы без текстового слоя, — OCR в текущей конфигурации не реализован;
- тем, кто ищет LMS, социальную сеть или универсальный чат, — продукт предназначен для личной самопроверки.
## Проблема и ценность
### AS-IS: без системы
1. Конспекты и методички хранятся в папках, облаках и почте.
2. Перед экзаменом студент заново ищет нужные материалы.
3. Для самопроверки он читает текст без обратной связи, ищет чужие тесты или составляет вопросы вручную.
4. Результаты не сохраняются, поэтому прогресс и динамика остаются субъективными.
### TO-BE: с MLExamHelper
1. Студент создаёт курс и загружает свои материалы.
2. Система извлекает текст и индексирует содержимое.
3. AI создаёт тест по выбранным материалам.
4. Студент проходит тест и отправляет ответы на проверку.
5. Система сохраняет результат, объяснения и статистику.
### Было / стало

| Аспект | Было | Стало |
| --- | --- | --- |
| Хранение | Файлы разбросаны по разным источникам | Структура «курс → материалы» |
| Самопроверка | Ручная или отсутствует | Тест генерируется из материала пользователя |
| Соответствие курсу | Готовые тесты могут не совпадать с конспектом | Вопросы строятся по выбранным документам |
| Обратная связь | «Кажется, я это знаю» | Процент, оценка, баллы и разбор ответов |
| Прогресс | Нет истории | Попытки и агрегированная статистика |
| Повторение | Непонятно, что повторять | Есть слабые вопросы и рекомендации в аналитике |
Ключевая ценность — не генерация вопросов «по теме вообще», а работа с конкретными материалами студента.
## Возможности
### Личный кабинет
- регистрация по email и паролю;
- вход, обновление сессии и выход;
- вход через VK ID;
- просмотр и изменение имени, фамилии и email;
- смена пароля.
### Курсы и материалы
- создание, просмотр, поиск, изменение и удаление курсов;
- загрузка материалов в курс;
- список материалов с пагинацией и статусами обработки;
- просмотр материала через временную подписанную ссылку;
- переименование, перенос, одиночное и массовое удаление материалов через API;
- ограничение загрузки — 50 МБ в backend и nginx.
**Фактический публичный контракт загрузки backend принимает PDF и DOCX.** Тип определяется по первым байтам файла. В ML-коде также есть парсеры PPTX, TXT и Markdown, но их доступность через пользовательский upload в текущем `master` не подтверждена.
### Индексация и RAG
- извлечение текста из документа;
- разбиение текста на фрагменты;
- создание embeddings;
- хранение фрагментов и векторов в PostgreSQL с pgvector;
- выбор релевантного контекста для генерации;
- связывание вопросов с исходными фрагментами через `source_chunk_id` во внутреннем контуре.
### Генерация тестов
- создание теста по одному или нескольким выбранным материалам;
- название и курс задаёт пользователь;
- доступны уровни сложности `easy`, `medium`, `hard`;
- количество и состав вопросов определяет ML по объёму материала;
- внутренние ограничения ML — от 1 до 30 вопросов;
- статусы теста: `CREATING`, `CREATED`, `ERROR`; значение `PASSED` присутствует в enum, но его текущее использование `[уточнить]`.
Поддерживаемые типы вопросов:

| Тип | Ответ студента | Эталон во внутреннем контуре |
| --- | --- | --- |
| `single_choice` | Один индекс варианта | `correct_index` |
| `multi_choice` | Несколько индексов | `correct_indexes` |
| `open_answer` | Короткий текст | `reference_answer`, опорные пункты |
### Прохождение и результат
- постраничная навигация по вопросам;
- отметки вопросов;
- сохранение черновика ответов в браузере;
- подтверждение завершения;
- асинхронная проверка через ML worker;
- результат `scorePct`, оценка 2–5 и статус попытки;
- балл за отдельный ответ в диапазоне 0–1;
- частичный зачёт для вопросов с несколькими ответами;
- правильный ответ, пояснение и feedback после проверки;
- повторное прохождение и экспорт результата в CSV.
В Wiki упоминается ИИ-чат на экране прохождения, но его реализация в текущем `master` не найдена — статус `[уточнить]`.
### Аналитика и готовность к сессии
- сводка по тестам через `GET /api/summary`;
- средний и лучший результат;
- количество попыток и доля пройденных попыток;
- динамика результатов;
- группировка по курсам и фильтры в интерфейсе;
- слабые вопросы и текстовые рекомендации;
- готовность курса к сессии на основании результатов последних попыток.
Готовность к сессии и часть временных показателей вычисляются на frontend и используют браузерное хранилище; это не отдельный серверный прогноз вероятности сдачи экзамена.
## Как это работает

```text
Файл пользователя
  → backend сохраняет объект в SeaweedFS
  → backend публикует ingest-задачу в Redis Streams
  → ML worker извлекает текст
  → текст разбивается на chunks
  → создаются embeddings
  → chunks и vectors сохраняются в PostgreSQL/pgvector
  → пользователь создаёт тест
  → backend публикует create-test-задачу
  → ML выбирает контекст и вызывает LLM
  → структурированный результат валидируется
  → backend сохраняет вопросы и эталонные ответы
  → пользователь отправляет попытку
  → backend публикует grade-test-задачу
  → ML проверяет ответы
  → backend сохраняет результат
  → frontend показывает оценку, разбор и аналитику
```
ML — фоновый Redis Streams consumer. Отдельного HTTP API у ML-сервиса нет.
Каналы `ingest`, `create-test` и `grade-test` заданы в `ml/app/contracts.py`. Доставка организована по модели at-least-once: зависшие записи могут вернуться в работу, поэтому обработка результатов должна оставаться идемпотентной.
## Архитектура

```mermaid
flowchart LR
    U[Студент] --> F[Frontend<br/>React SPA + nginx]
    F -->|REST /api| B[Backend<br/>Spring Boot]
    B -->|Данные приложения| P[(PostgreSQL 15<br/>+ pgvector)]
    B -->|Файлы| S[(SeaweedFS<br/>S3)]
    B <-->|Задачи и результаты| R[(Redis 7.4<br/>Streams)]
    R <--> M[ML worker<br/>Python 3.12]
    M -->|Чтение объектов| S
    M -->|Chunks, вопросы,<br/>проверка| P
    M -->|LLM и embeddings| L[OpenAI-совместимый API<br/>по умолчанию RouterAI]
    C[Certbot] -. TLS-файлы .-> F
```

| Компонент | Назначение |
| --- | --- |
| `frontend` | SPA, маршруты личного кабинета, тесты и аналитика; nginx раздаёт статику и проксирует API/S3. |
| `backend` | REST API, JWT, профиль, курсы, материалы, тесты, попытки, summary, ownership-проверки и миграции. |
| `ml` | Извлечение текста, RAG, генерация и оценивание; работает без входящего HTTP-порта. |
| `postgres` | Основные сущности, эталонные ответы, попытки, фрагменты и векторы. |
| `redis` | Redis Streams между backend и ML, blacklist access-токенов. |
| `seaweedfs` | S3-совместимое хранение материалов. |
| `certbot` | Тома для TLS-инфраструктуры; первоначальный выпуск сертификата текущим контейнером не автоматизирован. |
## Роли и доступ
В текущей модели есть один прикладной тип пользователя — студент. Отдельных ролей преподавателя и администратора нет.

| Возможность | Гость | Студент |
| --- | --- | --- |
| Регистрация и вход | Да | Да |
| Swagger/OpenAPI и health | Да | Да |
| Профиль | Нет | Только свой |
| Курсы | Нет | Список и операции в пределах своих курсов |
| Материалы | Нет | Свои материалы и подписанные ссылки |
| Тесты и вопросы | Нет | Свои тесты; вопросы без answer key |
| Попытки | Нет | Создание и чтение своих попыток |
| Аналитика | Нет | Своя сводка |
Механизмы доступа:
- защищённые запросы используют `Authorization: Bearer <accessToken>`;
- access JWT действует 60 минут по текущей настройке;
- refresh-токен передаётся в cookie `refresh_token`;
- cookie имеет `HttpOnly`, `Secure`, `SameSite=Strict`, `Path=/api/auth`;
- refresh-сессия действует 7 дней и ротируется при refresh;
- logout отзывает refresh-токен, очищает cookie и помещает access JWT в Redis blacklist до истечения;
- чужие курсы, материалы и тесты обычно дают `403`, чужая попытка маскируется как `404`;
- `QuestionResponse` не содержит `answerKey`, `correctAnswer` или `correct_index`;
- правильные ответы возвращаются в данных проверенной попытки;
- ссылка на объект S3 подписывается на 15 минут.
**Исключение, требующее внимания:** при создании теста backend проверяет владение курсом, но текущий `TestsService.create` не валидирует существование, владение и принадлежность каждого `materialId` этому курсу. До отдельной проверки нельзя считать весь сценарий полностью защищённым от IDOR.
## Технологии

| Слой | Технологии |
| --- | --- |
| Frontend | React 19, TypeScript, Vite, Tailwind CSS, React Router, Zustand, Axios, nginx |
| Backend | Java 21, Spring Boot, Spring Security, Spring Modulith, Spring Data JPA, Liquibase, MapStruct, springdoc-openapi |
| ML | Python 3.12, Pydantic, OpenAI SDK, Redis Streams, asyncpg, pgvector, pypdf, python-docx, python-pptx |
| Данные | PostgreSQL 15, pgvector, Redis 7.4, SeaweedFS 4.47 |
| Инфраструктура | Docker, Docker Compose, nginx, Let's Encrypt, GitHub Actions |
| Тестирование | JUnit, Testcontainers, JaCoCo, pytest, Playwright, Schemathesis, Allure |
## Структура репозитория

```text
MLExamHelper/
├── backend/
│   ├── src/main/java/com/examassistant/
│   │   ├── auth/                     # JWT, refresh, VK ID, профиль
│   │   ├── courses/                  # Курсы и ownership
│   │   ├── materials/                # Материалы и S3
│   │   ├── messaging/ и jobs/        # Задачи и результаты Redis Streams
│   │   ├── security/                 # Security, rate limit, blacklist
│   │   ├── summary/                  # Агрегированная статистика
│   │   └── tests/                    # Тесты, вопросы, попытки
│   ├── src/main/resources/           # properties и Liquibase
│   └── src/test/                     # Backend-тесты
├── frontend/
│   ├── src/api/                      # REST-клиенты и DTO-адаптеры
│   ├── src/pages/                    # Страницы приложения
│   ├── src/components/ и store/      # Layout и авторизация
│   └── nginx.conf                    # SPA, HTTPS и reverse proxy
├── ml/
│   ├── app/parsers/                  # Извлечение текста
│   ├── app/services/                 # RAG, генерация, проверка
│   ├── app/workers/                  # Redis Streams consumer
│   └── tests/                        # ML- и contract-тесты
├── tests/                            # pytest API и Playwright UI
├── .github/workflows/cicd.yml        # Backend tests и deploy
├── docker-compose.yml
└── .env.example
```
Миграции применяются Liquibase последовательно от `001-initial-schema.sql` до `006-redis-contract-v4.1.sql`. Перед обновлением работающего стенда нужна резервная копия БД; отдельная инструкция отката `[уточнить]`.
## Бизнес-цели и KPI
Это **цели пилота из проектной Wiki**, а не заявление о достигнутых значениях. Наличие полного событийного конвейера и фактические результаты измерений `[уточнить]`.
### Бизнес-цели

| Код | Цель | Приоритет | Основной способ оценки |
| --- | --- | --- | --- |
| BG-01 | Объединить курсы, материалы и тесты в одном пространстве | Must | Activation, engagement |
| BG-02 | Сократить время на самопроверку | Must | AI generation success, time-to-test |
| BG-03 | Сделать прогресс видимым | Must | Использование summary и аналитики |
| BG-04 | Обеспечить персональное хранение и изоляцию данных | Must, критично | Ноль инцидентов доступа |
| BG-05 | Проверить ценность AI-генерации | Ключевая | Adoption, рейтинг, завершённые тесты |
| BG-06 | Создать основу для развития | Should | Расширяемость и технический долг |
### North Star и активация
В документе бизнес-метрик North Star описана через **активацию**: пользователь за 7 дней после регистрации создаёт курс, получает материал в статусе `READY`, создаёт тест и завершает попытку.
Цель — активация не менее 35% от регистраций.
Отдельная страница Wiki называет North Star иначе: **Weekly Active Test Completers**, то есть число уникальных пользователей, завершивших хотя бы один тест за неделю. Единый канонический выбор North Star `[уточнить]`; для go/no-go ниже используются пороги из таблицы бизнес-метрик.
### Метрики M-01…M-14

| Код | Метрика | Формула | Источник | Цель MVP |
| --- | --- | --- | --- | --- |
| M-01 | Activation rate | активации / регистрации × 100% | БД | ≥35% |
| M-02 | Course conversion | пользователи с ≥1 курсом / зарегистрированные × 100% | БД | ≥60% |
| M-03 | Material adoption | пользователи с ≥1 ready material / зарегистрированные × 100% | БД | ≥50% |
| M-04 | File processing success | ready / uploaded × 100% | БД и события | ≥85% |
| M-05 | AI generation success | успешные генерации / запросы × 100% | События и БД | ≥90% |
| M-06 | Test start rate | начатые / созданные тесты × 100% | БД | ≥80% |
| M-07 | Test completion rate | завершённые / начатые попытки × 100% | БД | ≥80% |
| M-08 | Avg score | средний `scorePct` завершённых попыток | БД | Информационная |
| M-09 | AI quality rating | средний рейтинг AI-теста | Таблица feedback `[уточнить]` | ≥3,5/5 |
| M-10 | Retention D7 | вернувшиеся на D7 / когорта × 100% | События | ≥20%, гипотеза |
| M-11 | Stickiness | DAU / MAU × 100% | События | ≥10%, гипотеза |
| M-12 | API error rate | 5xx / все запросы × 100% | Мониторинг `[уточнить]` | ≤1% |
| M-13 | AI cost/user | стоимость токенов / активные пользователи | Логи провайдера | В бюджете |
| M-14 | Time-to-activation | медиана времени регистрация → первая завершённая попытка | Timestamps в БД | ≤3 дней, гипотеза |
Правила агрегации из Wiki:
- исключать тестовых пользователей;
- исключать удалённые сущности, если применимо к текущей модели;
- для результата использовать только завершённые попытки;
- средний результат считать по попыткам, а не по уникальным тестам;
- когорты и timestamps приводить к UTC.
### Go / No-Go пилота

| Критерий | Порог |
| --- | --- |
| Активация | ≥35% |
| Рейтинг AI | ≥3,5/5 |
| Материалы в `READY` | ≥85% |
| Доля API 5xx | ≤1% |
| Подтверждённые IDOR-инциденты | 0 |
Наличие тега `v1.0.0` не заменяет измерение этих показателей.
## API
Базовый путь — `/api`, без `/api/v1`.
Production base URL: `https://qaizzy.localhost.cc`.
Документация:
- [Swagger UI](https://qaizzy.localhost.cc/swagger-ui/index.html);
- [OpenAPI JSON](https://qaizzy.localhost.cc/v3/api-docs);
- статический `docs/05-api/openapi.yaml` в репозитории отсутствует — `[уточнить]`;
- подробные примеры и DTO: [api-docs.md](api-docs.md).

| Метод | Endpoint | Назначение | Успех |
| --- | --- | --- | --- |
| POST | `/api/auth/register` | Регистрация | `201` |
| POST | `/api/auth/login` | Вход | `200` |
| POST | `/api/auth/refresh` | Новая пара токенов | `200` |
| POST | `/api/auth/logout` | Выход и отзыв токенов | `204` |
| POST | `/api/auth/vk/callback` | Вход через VK ID | `200` |
| GET | `/api/user/me` | Текущий профиль | `200` |
| PUT | `/api/user/change/personal` | Изменение профиля | `204` |
| PUT | `/api/user/change/password` | Смена пароля | `204` |
| POST | `/api/courses` | Создание курса | `201` |
| GET | `/api/courses` | Поиск курсов | `200` |
| GET | `/api/courses/{id}` | Карточка курса | `200` |
| PUT | `/api/courses/{id}` | Изменение курса | `200` |
| DELETE | `/api/courses/{id}` | Удаление курса | `204` |
| POST | `/api/materials/upload` | Загрузка PDF/DOCX | `201` |
| GET | `/api/materials` | Материалы курса | `200` |
| GET | `/api/materials/{id}` | Материал и presigned URL | `200` |
| PUT | `/api/materials/change/{id}` | Переименование | `200` |
| DELETE | `/api/materials/{id}` | Удаление | `204` |
| POST | `/api/materials/move` | Перенос между своими курсами | `200` |
| DELETE | `/api/materials/bulk` | Массовое удаление | `204` |
| POST | `/api/tests` | Создание и запуск генерации | `201` |
| GET | `/api/tests` | Список и фильтры | `200` |
| GET | `/api/tests/{id}` | Карточка теста | `200` |
| GET | `/api/tests/{id}/questions` | Вопросы без ответов | `200` |
| DELETE | `/api/tests/{id}` | Удаление теста | `204` |
| POST | `/api/tests/{testId}/attempts` | Отправка ответов на проверку | `202` |
| GET | `/api/attempts/{attemptId}` | Статус и результат | `200` |
| GET | `/api/summary` | Сводка по тестам | `200` |
Для защищённых endpoint'ов:

```http
Authorization: Bearer <accessToken>
Content-Type: application/json
```
Refresh/logout дополнительно используют HttpOnly-cookie. Загрузка материала использует `multipart/form-data` и part `file`.
## Запуск через Docker Compose
> Текущая конфигурация рассчитана на production-сервер проекта. Домен `qaizzy.localhost.cc`, TLS-пути и абсолютные каталоги `/home/user1/ml-exam-helper/certbot/...` заданы прямо в конфигурации. Для другого сервера их нужно изменить.
### Требования
- Docker Engine;
- Docker Compose v2;
- свободные порты 80 и 443;
- DNS-записи основного, `www` и файлового доменов;
- ключ OpenAI-совместимого провайдера;
- TLS-сертификат, покрывающий используемые домены;
- параметры VK ID, если нужен этот способ входа.
### Шаг 1. Клонирование

```bash
git clone https://github.com/Diart435/MLExamHelper.git
cd MLExamHelper
```
### Шаг 2. Переменные окружения

```bash
cp .env.example .env
```
Файл `.env` не коммитится. Не передавайте его в issue, логи или скриншоты.

| Переменная | Обязательность | Назначение |
| --- | --- | --- |
| `POSTGRES_USER` | Да | Пользователь PostgreSQL |
| `POSTGRES_PASSWORD` | Да | Пароль PostgreSQL |
| `POSTGRES_DB` | Да | Имя базы |
| `S3_ACCESS_KEY` | Да | Access key SeaweedFS |
| `S3_SECRET_KEY` | Да | Secret key SeaweedFS |
| `S3_SIGNING_KEY` | Да | Ключ подписи SeaweedFS |
| `S3_EXTERNAL_URL` | Да | Публичный HTTPS URL файлового домена |
| `OPENROUTER_API_KEY` | Для AI | Ключ RouterAI или другого совместимого провайдера |
| `CORS` | Да | Origins через запятую без пробелов |
| `VK_CLIENT_ID` | Для VK | ID приложения VK ID |
| `VK_CLIENT_SECRET` | Для VK | Секрет приложения |
| `VK_SERVICE_TOKEN` | Для VK | Сервисный токен |
| `VK_REDIRECT_URI` | Для VK | Зарегистрированный callback |
| `HOST_IP` | `[уточнить]` | Есть в примере, но текущий Compose её не использует |
Дополнительные ML-настройки:

| Переменная | Значение по умолчанию |
| --- | --- |
| `LLM_BASE_URL` | `https://routerai.ru/api/v1` |
| `LLM_MODEL` | `deepseek/deepseek-v4.1-flash-1017` |
| `EMBED_MODEL` | `openai/text-embedding-3-small` |
| `LLM_AS_A_JUDGE` | Пусто; используется основная модель |
| `LLM_REASONING_EFFORT` | `none` |
| `LLM_REQUEST_TIMEOUT` | `300` секунд |
| `LOG_LEVEL` | `INFO` |
`OPENROUTER_API_KEY` — историческое имя переменной; это не требование использовать именно OpenRouter.
Перед production-запуском также задайте сильный `APP_JWT_SECRET`. Текущие `.env.example`, Compose и workflow не передают его явно — это риск, вынесенный в ограничения и pre-release check.
### Шаг 3. nginx и TLS
Текущий `frontend/nginx.conf` настраивает:
- `qaizzy.localhost.cc` и `www.qaizzy.localhost.cc` для SPA, API и Swagger;
- `files.qaizzy.localhost.cc` для S3;
- редирект HTTP → HTTPS;
- сертификаты из `/etc/letsencrypt/live/qaizzy.localhost.cc/`;
- максимальный размер тела загрузки 50 МБ.
При смене домена обновите:
1. `server_name`;
2. пути `ssl_certificate` и `ssl_certificate_key`;
3. `S3_EXTERNAL_URL`;
4. `CORS`;
5. `VK_REDIRECT_URI`;
6. абсолютные Certbot-пути в `docker-compose.yml`.
Certbot-контейнер в текущем Compose только поддерживает цикл ожидания. Первоначальный выпуск сертификата нужно выполнить отдельно.
### Шаг 4. Запуск и проверка

```bash
docker compose up -d --build
docker compose ps
```
Проверка readiness backend:

```bash
docker compose exec backend \
  curl -f http://localhost:8000/actuator/health/readiness
```
Просмотр логов:

```bash
docker compose logs -f backend ml
```
Проверка остальных контейнеров:

```bash
docker compose logs --tail=100 postgres redis seaweedfs frontend
```
Остановка без удаления Docker volumes:

```bash
docker compose down
```
Не используйте `docker compose down -v` без намерения удалить данные PostgreSQL, Redis и SeaweedFS.
## Локальная разработка
Production nginx требует готового TLS-сертификата. Для localhost проще использовать отдельные `nginx.local.conf` и Compose override либо запускать компоненты отдельно. Готовые local-файлы в репозитории отсутствуют — `[уточнить]`.
### Frontend
Dockerfile использует Node.js 20.

```bash
cd frontend
npm ci
printf 'VITE_API_URL=http://localhost:8080/api\n' > .env.local
npm run dev
```
Vite по умолчанию слушает `http://localhost:5173`.
Если backend работает напрямую, добавьте `http://localhost:5173` в `app.cors.allowed-origins`.
Команды: `npm run dev` — dev-сервер; `npm run lint` — ESLint; `npm run build` — production build; `npm run preview` — просмотр сборки. Режим `npm run dev:mock` существует, но наличие mock-backend `[уточнить]`.
### Backend
Требуются Java 21, PostgreSQL, Redis и S3-совместимое хранилище.

```bash
cd backend
./mvnw spring-boot:run
```
Без Docker профиля backend использует стандартный порт Spring Boot `8080`.
Проверьте `application.properties`:
- JDBC URL, пользователя и пароль PostgreSQL;
- `app.jwt.secret`;
- `app.cors.allowed-origins`;
- `storage.s3.endpoint` и `storage.s3.public-endpoint`;
- S3 credentials;
- параметры VK ID;
- Redis host/port при нестандартном запуске.
Docker-профиль включается через `SPRING_PROFILES_ACTIVE=docker` и задаёт порт `8000`.
### ML worker
Требуются Python 3.12, Redis, S3 и ключ LLM. Для постоянного vector store нужен PostgreSQL с pgvector.

```bash
cd ml
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
cp .env.example .env
python -m app.workers.rag
```
Заполните `ml/.env`.
`VECTOR_STORE_BACKEND=mem` подходит для изолированных ML-тестов и экспериментов, но не для полного backend-сценария: in-memory chunks теряются после перезапуска и не образуют общий контур с PostgreSQL. В Compose используется `VECTOR_STORE_BACKEND=pg`.
## Тестирование
### Backend

```bash
cd backend
./mvnw clean test
```
В репозитории есть unit-, repository-, service-, controller- и architecture-тесты. Для части тестов используются Testcontainers, поэтому требуется доступный Docker.
JaCoCo запускается в фазе `test`; отчёт формируется в `backend/target/site/jacoco/`.
### ML

```bash
cd ml
python -m pytest -q
```
Маркеры:
- `integration` — нужен живой Redis или PostgreSQL;
- `llm` — нужен LLM-провайдер;
- `network` — нужен внешний HTTP-доступ.
Запуск без этих групп:

```bash
python -m pytest -q -m "not integration and not llm and not network"
```
### Frontend

```bash
cd frontend
npm run lint
npm run build
```
### API и UI QA

```bash
cd tests
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
pytest
```
`tests/conftest.py` читает переменные `API_BASE_URL`, `API_REQUEST_TIMEOUT` и `API_TEST_PASSWORD`.
Пример:

```bash
API_BASE_URL=http://localhost:8080 \
API_TEST_PASSWORD='Strong123!' \
pytest -m smoke
```
Имена в `tests/.env.qa.example` (`QA_API_BASE_URL`, `QA_TEST_PASSWORD` и другие) не совпадают с переменными текущего `conftest.py`; автоматическая загрузка `.env.qa` также не показана в коде. Способ запуска QA-набора `[уточнить]`.
Каталог `tests/auto-tests/` содержит Playwright `*.spec.ts`, но отдельный `package.json` и Playwright config для них в репозитории отсутствуют. Команда запуска `[уточнить]`.
### Allure
Зависимость `allure-pytest` указана в `tests/requirements.txt`.
При установленном Allure CLI используйте `pytest --alluredir=allure-results`, затем `allure serve allure-results` из `tests/`. Pipeline публикации Allure-отчётов в CI `[уточнить]`.
## CI/CD
Workflow: `.github/workflows/cicd.yml`.
Триггер — push в `master`.
Порядок:
1. GitHub-hosted runner устанавливает Java 21 Temurin.
2. В `backend/` выполняется `mvn clean compile test`.
3. После успеха self-hosted runner получает репозиторий.
4. Runner создаёт `.env` из GitHub Secrets.
5. На сервере выполняется `docker compose up -d --build`.
Secrets workflow: `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB`, `S3_ACCESS_KEY`, `S3_SECRET_KEY`, `OPENROUTER_API_KEY`, `HOST_IP`, `VK_CLIENT_ID`, `VK_CLIENT_SECRET`, `S3_SIGNING_KEY`, `CORS`, `VK_SERVICE_TOKEN`, `VK_REDIRECT_URI`, `S3_EXTERNAL_URL`.
В текущем workflow не запускаются frontend lint/build и ML pytest как отдельные CI-шаги. Docker build frontend выполняется уже на self-hosted runner при деплое.
Тип окружения деплоя — production, staging или другое — `[уточнить]`: в workflow environment не указан.
## Известные ограничения
- В MVP одна прикладная роль; нет преподавателей, групп и публичного шаринга.
- Публичный upload backend принимает только PDF/DOCX до 50 МБ, хотя ML содержит более широкий набор парсеров.
- OCR отсутствует: скан без текстового слоя может завершиться ошибкой обработки.
- Аудио и видео в Docker не поддерживаются: FFmpeg не установлен, `WHISPER_ENABLED=false`.
- AI-генерация и оценка асинхронны; материал или тест могут перейти в `ERROR`.
- Качество вопросов и проверки открытых ответов зависит от исходного текста и внешней LLM.
- Access JWT хранится в `localStorage`, поэтому XSS остаётся критичным риском.
- Refresh-токены хранятся в БД в исходном виде, а не в виде хеша.
- При создании теста требуется отдельная валидация `materialIds`; текущий код её не выполняет.
- Повторный submit не имеет idempotency key; в отчёте регресса подтверждён дефект RACE-01 с дублированием попыток.
- Rate limit реализован: 60 запросов в минуту на IP, `429` и `Retry-After`. Его действие для распределённого deployment и обход через доверенные proxy-заголовки требует эксплуатационной проверки.
- В итоговом DAST-отчёте остаются замечания по security headers и раскрытию версии nginx.
- `APP_JWT_SECRET` не передан в текущем Compose; значение по умолчанию из `application.properties` нельзя использовать в production.
- `500` может содержать текст внутреннего исключения.
- nginx привязан к production-домену и абсолютным путям сертификатов.
- Первоначальный выпуск TLS не автоматизирован текущим Certbot-контейнером.
- Публичные Swagger/OpenAPI доступны без авторизации; необходимость ограничения `[уточнить]`.
- Отсутствует статический `openapi.yaml` в репозитории.
- Статус ИИ-чата на странице прохождения `[уточнить]`.
Подробности: [TROUBLESHOOTING.md](TROUBLESHOOTING.md), [SECURITY.md](SECURITY.md), [PRE-RELEASE-CHECK.md](PRE-RELEASE-CHECK.md).
## Вклад в проект
1. Выберите issue и согласуйте объём работы.
2. Создайте ветку от актуального `master`.
3. Используйте понятное имя: `feature/<task-id>-<name>`, `backend/<description>`, `frontend/<description>`, `ml/<description>` или `devops/<description>`.
4. Сохраняйте существующий `/api`-контракт либо явно согласуйте его изменение.
5. Добавьте или обновите тесты для новой логики.
6. Обновите OpenAPI/Swagger-аннотации и документацию при изменении API.
7. Перед PR запустите проверки затронутых компонентов.
8. Для UI приложите скриншоты и опишите проверенный сценарий.
9. Не коммитьте `.env`, приватные ключи, пароли, токены и пользовательские данные.
10. В PR укажите связь с issue, изменения, способ проверки и известные ограничения.
Полное руководство: [CONTRIBUTING.md](CONTRIBUTING.md).
Первый день в проекте: [ONBOARDING.md](ONBOARDING.md).
История релиза: [CHANGELOG.md](CHANGELOG.md).
## Документация
### Документы комплекта

| Файл | Содержание |
| --- | --- |
| [README.md](README.md) | Продукт, архитектура, запуск и разработка |
| [CHANGELOG.md](CHANGELOG.md) | Изменения v1.0.0 и known issues |
| [api-docs.md](api-docs.md) | REST API, DTO, curl и ошибки |
| [CONTRIBUTING.md](CONTRIBUTING.md) | Ветки, коммиты, тесты и PR |
| [ONBOARDING.md](ONBOARDING.md) | Первый день нового разработчика |
| [TROUBLESHOOTING.md](TROUBLESHOOTING.md) | Диагностика эксплуатационных проблем |
| [SECURITY.md](SECURITY.md) | Канал отчёта и границы security-политики |
| [PRE-RELEASE-CHECK.md](PRE-RELEASE-CHECK.md) | Противоречия и риски перед релизом |
### Карта Wiki

| Раздел | Ссылка |
| --- | --- |
| База знаний | [Wiki Home](https://github.com/Diart435/MLExamHelper/wiki/Home) |
| Видение и концепция | [Видение и концепция продукта](https://github.com/Diart435/MLExamHelper/wiki/Видение-и-концепция-продукта) |
| Паспорт проекта | [Паспорт проекта](https://github.com/Diart435/MLExamHelper/wiki/Паспорт-проекта) |
| AS-IS / TO-BE | [AS-IS / TO-BE](https://github.com/Diart435/MLExamHelper/wiki/AS%E2%80%90IS-%E2%80%90-TO%E2%80%90BE) |
| Бизнес-цели | [Бизнес-цели и задачи](https://github.com/Diart435/MLExamHelper/wiki/Бизнес%E2%80%90цели-и-задачи) |
| Бизнес-метрики | [Бизнес-метрики](https://github.com/Diart435/MLExamHelper/wiki/Бизнес%E2%80%90метрики) |
| Команды и интеграции | [Backend](https://github.com/Diart435/MLExamHelper/wiki/Backend), [Frontend](https://github.com/Diart435/MLExamHelper/wiki/Frontend), [ML](https://github.com/Diart435/MLExamHelper/wiki/ML), [API](https://github.com/Diart435/MLExamHelper/wiki/API-и-системные-интеграции) |
| Качество и процессы | [UI/UX](https://github.com/Diart435/MLExamHelper/wiki/UI%E2%80%90UX), [QA](https://github.com/Diart435/MLExamHelper/wiki/QA), [Команда](https://github.com/Diart435/MLExamHelper/wiki/Процесс-и-команда), [Регресс v1.0.0](https://github.com/Diart435/MLExamHelper/wiki/Итоговый-отчет-регресса-v1.0.0) |
Если команда планирует хранить версионированную документацию в Git, структуру `docs/00-governance`, `docs/01-general`, `docs/01-business`, `docs/02-system-analysis`, `docs/04-architecture`, `docs/05-api`, `docs/07-ui-ux`, `docs/09-security` и `docs/11-operations` необходимо создать и убрать `docs/` из `.gitignore` либо изменить правило. Сейчас эти пути не существуют.
## Авторы и contributors
Список ниже основан на странице [GitHub Contributors](https://github.com/Diart435/MLExamHelper/graphs/contributors) и истории коммитов. Это contributors репозитория, а не исчерпывающий список всех участников продуктовой команды.

| Contributor | Участник | Основная область в проекте |
| --- | --- | --- |
| [Diart435](https://github.com/Diart435) | Владислав Плешков | Backend, инфраструктура |
| [Danil6789](https://github.com/Danil6789) | Данила Сотников | ML |
| [Raxesm](https://github.com/Raxesm) | Максим Жалнин | Frontend |
| [VulSil](https://github.com/VulSil) | Илья Ермаков | Backend |
| [Yeker34](https://github.com/Yeker34) | Андрей Каранда | Frontend |
| [darvigettad](https://github.com/darvigettad) | Евгений Малёв | QA |
| [ArsikMarsik](https://github.com/ArsikMarsik) | Арслан | PO, UI/UX, аналитика |
Отдельное спасибо всем участникам команды MLExamHelper за аналитику, UI/UX, разработку, тестирование и эксплуатацию проекта.
