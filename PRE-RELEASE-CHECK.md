# Pre-release check MLExamHelper v1.0.0

Дата подготовки: 20 декабря 2026 года.

Проверка объединяет:

- исходный код `master` / тег `v1.0.0`;
- PR #53–#114 и issues #1–#101;
- GitHub Wiki;
- текущие README, changelog и API-описание из этого комплекта;
- итоговый регресс 17–18 декабря 2026 года.

Это статическая проверка документации и кода. Полный запуск тестов и живой OpenAPI при подготовке не выполнялись. Подключение к production `/v3/api-docs` не удалось, поэтому живой JSON-контракт требует отдельной сверки.

## Итог

**Безусловный GO не рекомендован до закрытия Blocker-пунктов.**

Итоговый регресс Wiki даёт «GO с неблокирующими замечаниями», но текущая статическая сверка выявила дополнительные риски, которые нужно либо исправить, либо явно принять владельцу продукта и security-ответственному.

## Таблица проблем

| Проблема | Файл / источник | Приоритет | Рекомендация |
| --- | --- | --- | --- |
| JWT secret не передан в Compose/workflow; возможен известный дефолт | `application.properties`, `docker-compose.yml`, `cicd.yml` | **Blocker** | Передавать `APP_JWT_SECRET` из защищённого хранилища, fail-fast при отсутствии, ротировать production-секрет, если использовался дефолт. |
| Нет проверки существования, владельца и course membership каждого `materialId` | `TestsService.create` | **Blocker** | Загрузить все материалы, проверить количество, владельца, `courseId` и `READY`; добавить negative/IDOR-тесты. |
| Дубликаты `materialIds` могут нарушить PK и дать 500 | `TestsService.saveMaterialsTest` | High | Дедуплицировать вход до создания `materials_test`; добавить тест с повторным UUID. |
| `docs/` отсутствует и одновременно исключён из Git | `.gitignore`, ТЗ документации | High | Решить, должна ли документация версионироваться; убрать/сузить ignore и добавить канонические документы. |
| Ожидаемый `docs/05-api/openapi.yaml` отсутствует | `docs/`, springdoc | High | Сохранить сгенерированный OpenAPI в Git и добавить contract check в CI. |
| Wiki содержит несовместимый старый API: `/api/v1`, cookie session, другой error format | `Общие правила API`, `Коды HTTP и ошибки` | High | Пометить старые страницы Archive или обновить до `/api`, Bearer JWT и `ApiError`. |
| Публичные форматы файлов расходятся: ТЗ/Wiki обещают больше, backend принимает PDF/DOCX | `MaterialsService`, Wiki, README | High | Описывать PDF/DOCX как фактический upload; либо реализовать остальные форматы end-to-end и обновить тесты. |
| Лимит файла в старой Wiki — 10 МБ, в коде — 50 МБ | Wiki, `MaterialController`, nginx | Med | Оставить единый актуальный лимит 50 МБ во всех документах и acceptance criteria. |
| Публичная генерация не проверяет `READY` выбранных материалов в текущем методе | `TestsService.create` | High | Вместе с ownership-проверкой отклонять неготовые материалы и возвращать документированный 4xx. |
| Подтверждён RACE-01: параллельный submit создаёт дубли попыток | `AttemptsService.submit`, итоговый регресс | High | Добавить серверную идемпотентность/уникальное ограничение и concurrency regression test. |
| Отчёт говорит GO, но release/security issues остаются открытыми | Итоговый регресс, #80, #81, #100 | High | Провести явное Go/No-Go review, закрыть или принять риски с владельцем и сроком. |
| В отчёте IDOR PASS, но код содержит непроверенный `materialIds` path | Итоговый регресс, `TestsService` | High | Расширить IDOR-матрицу этим сценарием; не полагаться только на предыдущие 4/4 проверки. |
| Security headers и версия nginx остаются известными замечаниями | `frontend/nginx.conf`, итоговый DAST | Med | Добавить согласованные headers и `server_tokens off`; повторить DAST. |
| `500` возвращает `ex.getMessage()` | `GlobalExceptionHandler` | High | Возвращать безопасное сообщение и correlation ID; детали оставлять только в защищённых логах. |
| В `application.properties` есть дефолтные DB/S3 credentials | `application.properties` | High | Убрать рабочие дефолты, требовать env; проверить историю Git и ротировать значения при реальном использовании. |
| `.env.example` неполон относительно Compose/workflow | `.env.example`, `cicd.yml` | Med | Добавить `VK_SERVICE_TOKEN`, `VK_REDIRECT_URI`, LLM-настройки и `APP_JWT_SECRET` без реальных значений. |
| CI запускает только backend Maven tests | `.github/workflows/cicd.yml` | High | Добавить frontend lint/build и ML unit tests до deploy; QA — отдельным профилем. |
| Self-hosted deploy происходит сразу после backend tests | `cicd.yml` | High | Добавить явное environment/approval или документировать принятую модель continuous deployment. |
| Назначение deploy-сервера не зафиксировано; Wiki/TZ упоминают staging | `cicd.yml`, Wiki | Med | Указать environment, секреты окружения и правила продвижения staging → production. |
| Готовых localhost-конфигов нет | `nginx.conf`, Compose, ONBOARDING | High | Добавить `docker-compose.local.yml` и `nginx.local.conf`; проверить happy path на чистой машине. |
| Secure refresh-cookie затрудняет localhost HTTP auth | `AuthController`, локальный запуск | Med | Документировать поддерживаемый localhost HTTPS либо безопасный dev-only cookie profile. |
| QA env example не совпадает с `conftest.py` | `tests/.env.qa.example`, `tests/conftest.py` | High | Унифицировать имена `QA_*`/`API_*`, добавить загрузку env и проверенную команду. |
| Playwright `spec.ts` есть, но отдельные package/config отсутствуют | `tests/auto-tests/` | High | Добавить воспроизводимый Playwright project или перенести сценарии в подтверждённый QA-toolchain. |
| Allure dependency есть, но pipeline публикации отчёта не подтверждён | `tests/requirements.txt`, CI | Low | Документировать CLI и сохранение артефактов либо убрать неподтверждённое обещание. |
| North Star определена двумя разными способами | `Бизнес-метрики`, `North-Star-Metric` | Med | Выбрать каноническую NSM; активацию оставить отдельной go/no-go метрикой. |
| KPI заявлены, но полный сбор событий/мониторинга не подтверждён | Wiki, README | High | Отметить KPI как цели; перед пилотом проверить SQL/события/дашборды и исключение тестовых пользователей. |
| `SummaryTest.percentOfCorrect` не заполняется текущим service | `SummaryService`, `SummaryTest` | Med | Заполнить поле или удалить после согласования API; обновить frontend и OpenAPI. |
| Boolean JSON имена `passed/isPassed`, `correct/isCorrect` требуют живой сверки | Summary DTO, frontend | Med | Сохранить живой OpenAPI и добавить сериализационные contract tests. |
| В примере живого OpenAPI могут быть дополнительные поля Spring Page | Spring Data, api-docs | Low | Зафиксировать фактический JSON и не требовать от клиента точного отсутствия дополнительных полей. |
| Refresh-токены хранятся в БД открытым текстом | `RefreshTokenService`, entity | High | Обсудить хранение hash и reuse detection; добавить security task. |
| Login messages позволяют различать зарегистрированный email | `AuthService` | Med | Использовать единое сообщение и проверить rate limit для auth. |
| Access JWT и черновики находятся в localStorage | `frontend/src/api/client.ts`, `tests.ts` | Med | Усилить XSS/CSP, ограничить чувствительные данные; не представлять localStorage как безопасное хранилище. |
| Подробные LLM payload logs могут содержать контент и PII | ML config/logging | High | Отключить payload logs в production по умолчанию, ввести redaction и доступ к логам по ролям. |
| S3 presigned URL живёт 15 минут и не требует JWT после выдачи | `MaterialsService` | Med | Подтвердить приемлемость TTL, не логировать URL; рассмотреть более короткий срок. |
| Очистка S3 при каскадном удалении курса не подтверждена | Courses/Materials services | Med | Проверить orphan objects и документировать retention/deletion. |
| Certbot не выполняет первоначальный выпуск TLS | Compose | Med | Добавить документированный bootstrap/renewal процесс и проверку renewal. |
| Абсолютные серверные пути затрудняют перенос | Compose | Med | Заменить на относительные/project volumes или параметризовать окружение. |
| Нет подтверждённой rollback-инструкции для шести Liquibase-миграций | `db/changelog/` | High | Перед deploy сделать backup, проверить миграции на копии и описать rollback/forward-fix. |
| PR #114 входит в тег, хотя исходный диапазон ТЗ заканчивается #113 | Git tag, CHANGELOG | Low | Оставить #114 в релизе и явно фиксировать tag target при будущих проверках. |
| Живой OpenAPI при подготовке недоступен | Production `/v3/api-docs` | High | Повторить запрос из разрешённой сети и сверить каждый пример перед публикацией API-документации. |
| ИИ-чат упомянут в Wiki, но не найден в текущем frontend | Wiki, `TestQuestionPage.tsx` | Med | Подтвердить удаление/отложенность; убрать из текущих возможностей до реализации. |
| Лицензия проекта отсутствует | Корень репозитория | Low | Выбрать лицензию с правообладателями; до этого не заявлять конкретную open-source лицензию. |

## Обязательные migration notes перед deploy

1. Зафиксировать текущий commit и Docker images.
2. Сделать резервную копию PostgreSQL и при необходимости S3.
3. Проверить шесть Liquibase changesets на копии данных.
4. Убедиться, что PostgreSQL имеет pgvector и достаточно места.
5. Задать новый `APP_JWT_SECRET` и остальные обязательные env.
6. Проверить DNS/TLS/S3 external URL.
7. После deploy проверить readiness, регистрацию/вход, upload, генерацию и завершение попытки.
8. Подготовить forward-fix или проверенный rollback; простой откат кода не откатывает уже применённые SQL-миграции автоматически.

## Минимальный повторный release gate

| Проверка | Критерий |
| --- | --- |
| Backend | `./mvnw clean test` PASS |
| Frontend | `npm run lint` и `npm run build` PASS |
| ML | pytest без внешних групп PASS; integration/LLM — по release-плану |
| Security | JWT secret задан; `materialIds` ownership исправлен и проверен |
| API | Сохранённый OpenAPI совпадает с живым; примеры проверены |
| Concurrency | Параллельный submit не создаёт нежелательные дубли |
| Local | Чистый happy path по ONBOARDING воспроизведён |
| Docs | Форматы, лимиты, `/api`, cookies и error format не противоречат коду |
| Operations | Backup, migration и rollback/forward-fix подтверждены |
| Product | Go/No-Go и открытые риски подписаны ответственными `[уточнить]` |

## Что остаётся `[уточнить]`

- фактический production/staging environment;
- контакты release owner и security maintainer;
- живой OpenAPI и спорные JSON-имена;
- поддерживаемый QA/Playwright runner;
- наличие staging, мониторинга, бэкапов и alerting;
- измеренные значения KPI;
- каноническая North Star;
- поддерживаемый localhost auth flow;
- сроки исправления принятых рисков.
