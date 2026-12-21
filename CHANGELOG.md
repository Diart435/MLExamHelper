# Changelog

Все значимые изменения MLExamHelper документируются в этом файле.

Формат основан на [Keep a Changelog 1.1.0](https://keepachangelog.com/ru/1.1.0/), версионирование — [Semantic Versioning](https://semver.org/lang/ru/).

## [Unreleased]

Подтверждённых изменений после `v1.0.0` на момент подготовки документа нет.

Открытая работа по выпуску и стабилизации отслеживается в issues [#75–#101](https://github.com/Diart435/MLExamHelper/issues). Их открытый статус не следует автоматически считать неработающей функциональностью: часть задач относится к повторным проверкам, документации и release management.

## [1.0.0] — 2026-12-18

Тег `v1.0.0` указывает на merge PR #114.

### Added

- Добавлен каскад ML-генерации теста и доработан внутренний конвейер создания задания ([#53](https://github.com/Diart435/MLExamHelper/pull/53)).
- Добавлен API прогресса и сводные метрики по тестам для страницы «Мой прогресс» ([#54](https://github.com/Diart435/MLExamHelper/pull/54), [#1](https://github.com/Diart435/MLExamHelper/issues/1), [#3](https://github.com/Diart435/MLExamHelper/issues/3)).
- Добавлены подготовка метрик прогресса и ML-логика для их отображения ([#4](https://github.com/Diart435/MLExamHelper/issues/4), [#15](https://github.com/Diart435/MLExamHelper/issues/15)).
- Добавлен rate limiter для запросов backend ([#56](https://github.com/Diart435/MLExamHelper/pull/56), [#73](https://github.com/Diart435/MLExamHelper/issues/73)).
- Добавлены unit-тесты rate limiter и последующие корректировки ограничений ([#60](https://github.com/Diart435/MLExamHelper/pull/60), [#62](https://github.com/Diart435/MLExamHelper/pull/62), [#63](https://github.com/Diart435/MLExamHelper/pull/63), [#64](https://github.com/Diart435/MLExamHelper/pull/64)).
- В ответ списка тестов добавлены сведения о последней попытке для отображения в интерфейсе ([#66](https://github.com/Diart435/MLExamHelper/pull/66)).
- Добавлен экран результата теста ([#68](https://github.com/Diart435/MLExamHelper/pull/68), [#50](https://github.com/Diart435/MLExamHelper/issues/50)).
- Добавлен вывод баллов и итогового статуса результата проверки ([#21](https://github.com/Diart435/MLExamHelper/issues/21)).
- Добавлена готовность курса к сессии на карточке курса ([#70](https://github.com/Diart435/MLExamHelper/issues/70), [#71](https://github.com/Diart435/MLExamHelper/pull/71)).
- Добавлена карточка теста с кнопками «Начать» и «Продолжить» ([#47](https://github.com/Diart435/MLExamHelper/issues/47), [#72](https://github.com/Diart435/MLExamHelper/pull/72)).
- Добавлен экран прохождения с компонентами для типов вопросов, навигацией по вопросам и подтверждением сдачи ([#48](https://github.com/Diart435/MLExamHelper/issues/48), [#49](https://github.com/Diart435/MLExamHelper/issues/49)).
- Добавлены автотесты страниц материалов и тестов ([#20](https://github.com/Diart435/MLExamHelper/issues/20), [#29](https://github.com/Diart435/MLExamHelper/issues/29)).
- Добавлены итерации адаптивной вёрстки интерфейса ([#102](https://github.com/Diart435/MLExamHelper/pull/102)–[#108](https://github.com/Diart435/MLExamHelper/pull/108)).
- Для S3 настроен отдельный домен и связанная nginx/DNS-конфигурация ([#111](https://github.com/Diart435/MLExamHelper/pull/111)–[#113](https://github.com/Diart435/MLExamHelper/pull/113)).

### Changed

- Изменена логика endpoint'а получения тестов ([#67](https://github.com/Diart435/MLExamHelper/pull/67)).
- Максимальная длина открытого ответа в интерфейсе увеличена до 140 символов ([#69](https://github.com/Diart435/MLExamHelper/pull/69)).
- Доработана аналитика и её frontend-представление ([#110](https://github.com/Diart435/MLExamHelper/pull/110)).
- Актуализированы проектная, backend-, frontend-, ML- и QA-документация ([#26](https://github.com/Diart435/MLExamHelper/issues/26), [#27](https://github.com/Diart435/MLExamHelper/issues/27), [#28](https://github.com/Diart435/MLExamHelper/issues/28), [#30](https://github.com/Diart435/MLExamHelper/issues/30), [#33](https://github.com/Diart435/MLExamHelper/issues/33), [#37](https://github.com/Diart435/MLExamHelper/issues/37), [#38](https://github.com/Diart435/MLExamHelper/issues/38)).
- Проработаны состояния загрузки и ошибок в пользовательском интерфейсе ([#31](https://github.com/Diart435/MLExamHelper/issues/31)).

### Fixed

- Исправлена ошибка `500` в сценарии summary/тестов ([#55](https://github.com/Diart435/MLExamHelper/pull/55)).
- Исправлена ошибка `cglibproxy` ([#58](https://github.com/Diart435/MLExamHelper/pull/58)).
- Исправлен порядок фильтров backend ([#59](https://github.com/Diart435/MLExamHelper/pull/59)).
- Исправлено отображение оценки после завершения теста ([#61](https://github.com/Diart435/MLExamHelper/pull/61), [#6](https://github.com/Diart435/MLExamHelper/issues/6)).
- Исправлен счётчик тестов курса после создания теста ([#5](https://github.com/Diart435/MLExamHelper/issues/5)).
- Исправлен поиск тестов, находящихся не на первой странице ([#12](https://github.com/Diart435/MLExamHelper/issues/12)).
- Исправлено одновременное отображение ошибки запроса и пустого состояния «Тесты не найдены» ([#13](https://github.com/Diart435/MLExamHelper/issues/13)).
- Исправлено отображение материалов после смены аккаунта ([#14](https://github.com/Diart435/MLExamHelper/issues/14)).
- Возвращены таблица тестов и корректные состояния кнопок ([#74](https://github.com/Diart435/MLExamHelper/pull/74)).
- Исправлены backend-тесты и DTO курсов/тестов ([#109](https://github.com/Diart435/MLExamHelper/pull/109)).
- Исправлен маршрут после регистрации ([#114](https://github.com/Diart435/MLExamHelper/pull/114)).

### Security

- Пароли хешируются BCrypt.
- Для защищённых API используется JWT access-токен с TTL 60 минут.
- Refresh-токен передаётся в `HttpOnly`, `Secure`, `SameSite=Strict` cookie с `Path=/api/auth`; срок хранения — 7 дней.
- Refresh-токен ротируется при обновлении и отзывается при logout.
- При logout access-токен помещается в Redis blacklist на оставшееся время жизни, refresh-cookie очищается.
- Реализованы ownership-проверки курсов, материалов, тестов и попыток; чужой ресурс даёт `403` или `404` в зависимости от сущности.
- `QuestionResponse` не раскрывает `answerKey`, `correctAnswer` и `correct_index` при получении вопросов.
- Реализован общий rate limit 60 запросов в минуту на IP; при превышении возвращаются `429`, `Retry-After` и `X-RateLimit-Remaining` на успешных ответах.
- Загрузка материалов проверяет размер и сигнатуру PDF/DOCX по первым байтам.
- В итоговом расширенном прогоне 17 декабря 2026 года зафиксированы 54/54 негативные API-проверки PASS, 3/3 нагрузочных профиля PASS и отсутствие обходов auth/IDOR/инъекций в согласованном объёме DAST. Это результат конкретного прогона, а не гарантия отсутствия уязвимостей.

### Deprecated

Подтверждённых deprecated-изменений в проверенных источниках нет.

### Removed

Подтверждённых удалений функций в проверенных источниках нет.

### Known Issues

- **RACE-01:** параллельные `POST /api/tests/{testId}/attempts` могут создать несколько попыток и задач оценки вместо одной. Подтверждено в отчёте регресса 18 декабря 2026 года.
- **SEC-01:** в итоговом DAST-отчёте отмечены отсутствующие или неполные security headers, включая HSTS, CSP, Referrer-Policy и Permissions-Policy.
- **SEC-02:** заголовок `Server` раскрывает версию nginx.
- **Ownership `materialIds`:** текущий `TestsService.create` проверяет владение курсом, но не проверяет каждый `materialId` на существование, владение и принадлежность курсу. Требуется отдельное исправление и регрессионная проверка.
- **JWT secret:** `APP_JWT_SECRET` не передаётся текущим Compose/workflow; production не должен использовать значение по умолчанию из `application.properties`.
- **Документация:** каталог `docs/` исключён через `.gitignore`, а ожидаемый `openapi.yaml` отсутствует в репозитории.
- **API-контракт:** часть старых Wiki-страниц описывает cookie-сессии, `/api/v1`, лимит 10 МБ и иные форматы ошибок; актуальный код использует `/api`, Bearer JWT, 50 МБ и `ApiError`.
- **QA-запуск:** имена переменных в `tests/.env.qa.example` не совпадают с текущим `tests/conftest.py`; воспроизводимая команда полного QA-набора `[уточнить]`.

## Ссылки

- [Релизный тег v1.0.0](https://github.com/Diart435/MLExamHelper/releases/tag/v1.0.0)
- [Итоговый отчёт регресса v1.0.0](https://github.com/Diart435/MLExamHelper/wiki/Итоговый-отчет-регресса-v1.0.0)
- [PRE-RELEASE-CHECK.md](PRE-RELEASE-CHECK.md)

[Unreleased]: https://github.com/Diart435/MLExamHelper/compare/v1.0.0...HEAD
[1.0.0]: https://github.com/Diart435/MLExamHelper/releases/tag/v1.0.0
