# MLExamHelper API

Документация REST API по исходному коду ветки `master` и тега `v1.0.0`.

Источники: контроллеры и DTO в `backend/src/main/java`, `frontend/src/api`, страница Wiki «API и системные интеграции». Локальный `docs/05-api/openapi.yaml` отсутствует. Получить живой OpenAPI при подготовке документа не удалось, поэтому спорные детали отмечены `[уточнить]`.

## 1. Базовые правила

| Параметр | Значение |
| --- | --- |
| Production base URL | `https://qaizzy.localhost.cc` |
| Backend локально без Docker-профиля | `http://localhost:8080` |
| Backend внутри Docker-сети | `http://backend:8000` |
| Префикс API | `/api`, без `/v1` |
| JSON | `application/json` |
| Upload | `multipart/form-data` |
| Идентификаторы | UUID |
| Даты | ISO-8601; backend использует `OffsetDateTime` / `Instant` |
| Access | `Authorization: Bearer <accessToken>` |
| Refresh | HttpOnly-cookie `refresh_token` |

Swagger UI: <https://qaizzy.localhost.cc/swagger-ui/index.html>

OpenAPI JSON: <https://qaizzy.localhost.cc/v3/api-docs>

### 1.1. Переменные для примеров

```bash
BASE_URL='https://qaizzy.localhost.cc'
ACCESS_TOKEN='<accessToken>'
COURSE_ID='<course-uuid>'
MATERIAL_ID='<material-uuid>'
TEST_ID='<test-uuid>'
QUESTION_ID='<question-uuid>'
ATTEMPT_ID='<attempt-uuid>'
```

Все ID, токены, даты и ответы ниже — иллюстративные примеры, а не данные реальных пользователей.

### 1.2. Аутентификация

Для защищённого запроса:

```http
Authorization: Bearer <accessToken>
```

Refresh-cookie:

```text
refresh_token=<token>;
Path=/api/auth;
HttpOnly;
Secure;
SameSite=Strict;
Max-Age=604800
```

Access JWT действует 60 минут. Refresh-запись действует 7 дней. При refresh выдаются новые access и refresh, старый refresh отзывается.

Logout отзывает refresh, очищает cookie и добавляет переданный Bearer access в Redis blacklist на оставшийся TTL.

### 1.3. Пагинация

Query-параметры:

| Параметр | Описание |
| --- | --- |
| `page` | Номер страницы с нуля |
| `size` | Размер страницы |
| `sort` | `field,asc` или `field,desc` |

Типичный Spring `Page`:

```json
{
  "content": [],
  "totalPages": 0,
  "totalElements": 0,
  "size": 10,
  "number": 0,
  "numberOfElements": 0,
  "first": true,
  "last": true,
  "empty": true
}
```

Дополнительные технические поля `Pageable`/`Sort` могут присутствовать в JSON; их точный состав зависит от сериализации Spring. Клиенту достаточно перечисленных полей.

Ограничения:

- курсы: `size=10` по умолчанию, верхней границы в контроллере нет;
- тесты: `size=10` по умолчанию, `1…100`;
- материалы: используется Spring `Pageable`, обычно `size=20` по умолчанию; верхней границы в контроллере нет.

### 1.4. Коды ответов

| Код | Значение в проекте |
| --- | --- |
| `200` | Чтение, изменение, login, refresh, VK callback |
| `201` | Регистрация, создание курса, материала или теста |
| `202` | Попытка принята в асинхронную проверку |
| `204` | Удаление, изменение профиля/пароля, logout |
| `400` | Ошибка валидации, UUID, файла или формы ответа |
| `401` | Нет/недействителен access или refresh, неверные credentials |
| `403` | Ресурс существует, но доступ запрещён |
| `404` | Ресурс не найден; чужая попытка маскируется под 404 |
| `409` | Email занят или тест ещё не готов |
| `429` | Превышен общий rate limit |
| `500` | Необработанная ошибка |

### 1.5. Ошибки

Основной `ApiError`:

```json
{
  "timestamp": "2026-12-18T12:00:00Z",
  "status": 400,
  "error": "Bad Request",
  "message": "Title is required",
  "path": "/api/courses"
}
```

Spring Security может вернуть ошибку без `timestamp`:

```json
{
  "status": 401,
  "error": "Unauthorized",
  "message": "Authentication required",
  "path": "/api/user/me"
}
```

Rate limit:

```http
HTTP/1.1 429 Too Many Requests
Retry-After: 1
Content-Type: application/json
```

```json
{
  "error": "Too many requests. Please try again later."
}
```

На ответах, прошедших limiter, присутствует `X-RateLimit-Remaining`.

Старые Wiki-страницы с вложенным форматом `{ "error": { "code": ... } }`, кодами `413`, `415`, `422`, `503` и обязательным `request_id` не соответствуют текущему обработчику. Не используйте их как фактический контракт.

## 2. Auth

| Метод | Путь | Auth | Тело | Успех | Типовые ошибки |
| --- | --- | --- | --- | --- | --- |
| POST | `/api/auth/register` | Нет | `RegisterRequest` | `201 AuthResponse` + cookie | 400, 409, 429 |
| POST | `/api/auth/login` | Нет | `LoginRequest` | `200 AuthResponse` + cookie | 400, 401, 429 |
| POST | `/api/auth/refresh` | Refresh-cookie | Нет | `200 AuthResult` + новая cookie | 400, 401, 429 |
| POST | `/api/auth/logout` | Refresh-cookie; Bearer опционально | Нет | `204` + очистка cookie | 400, 401, 429 |
| POST | `/api/auth/vk/callback` | Нет | `VkCallbackRequest` | `200 Map` + cookie | 401, 429, 500 |

### 2.1. Регистрация

Поля:

| Поле | Правила |
| --- | --- |
| `email` | Обязательный email |
| `password` | Обязательный, 8–20 символов |
| `firstName` | Обязательный, до 100 символов |
| `lastName` | Обязательный, до 100 символов |

```bash
curl -i "$BASE_URL/api/auth/register" \
  -c cookies.txt \
  -H 'Content-Type: application/json' \
  -d '{
    "email": "student@example.test",
    "password": "Strong123!",
    "firstName": "Иван",
    "lastName": "Иванов"
  }'
```

Успех `201`:

```json
{
  "userId": "11111111-1111-1111-1111-111111111111",
  "email": "student@example.test",
  "firstName": "Иван",
  "lastName": "Иванов",
  "accessToken": "<jwt>"
}
```

Refresh-токен в теле не возвращается.

Ошибки:

- `400` — пустые поля, невалидный email или пароль вне 8–20;
- `409` — `Email already registered`;
- `429` — превышен лимит запросов.

### 2.2. Вход

```bash
curl -i "$BASE_URL/api/auth/login" \
  -c cookies.txt \
  -H 'Content-Type: application/json' \
  -d '{
    "email": "student@example.test",
    "password": "Strong123!"
  }'
```

Успех `200` имеет ту же структуру `AuthResponse`.

При входе предыдущие refresh-токены пользователя отзываются.

Ошибки:

- `400` — валидация;
- `401` — `This email doesn't exist` или `Password is incorrect`;
- `429` — лимит.

Разные сообщения для отсутствующего email и неверного пароля раскрывают факт регистрации; это известная особенность, а не рекомендуемый контракт.

### 2.3. Refresh

```bash
curl -i "$BASE_URL/api/auth/refresh" \
  -b cookies.txt \
  -c cookies.txt \
  -X POST
```

Успех `200`:

```json
{
  "accessToken": "<new-jwt>"
}
```

Отсутствие cookie или недействительный/истёкший/отозванный токен даёт `401`.

### 2.4. Logout

```bash
curl -i "$BASE_URL/api/auth/logout" \
  -b cookies.txt \
  -X POST \
  -H "Authorization: Bearer $ACCESS_TOKEN"
```

Успех `204`, тело отсутствует. Без refresh-cookie запрос завершается `401`.

### 2.5. VK ID callback

Тело:

```json
{
  "code": "<authorization-code>",
  "codeVerifier": "<pkce-verifier>",
  "state": "<state>",
  "deviceId": "<device-id>"
}
```

```bash
curl -i "$BASE_URL/api/auth/vk/callback" \
  -c cookies.txt \
  -H 'Content-Type: application/json' \
  -d '{
    "code": "<authorization-code>",
    "codeVerifier": "<pkce-verifier>",
    "state": "<state>",
    "deviceId": "<device-id>"
  }'
```

Успех `200`:

```json
{
  "accessToken": "<jwt>",
  "email": "student@example.test",
  "firstName": "Иван",
  "lastName": "Иванов"
}
```

`userId` в этом ответе отсутствует. Ошибки внешнего VK API могут быть преобразованы в `401` или `500`; полная таблица `[уточнить]`.

## 3. User

Все endpoint'ы требуют Bearer.

| Метод | Путь | Тело | Успех | Ошибки |
| --- | --- | --- | --- | --- |
| GET | `/api/user/me` | Нет | `200 UserDTO` | 401, 404, 429 |
| PUT | `/api/user/change/personal` | `PersonalChangeRequest` | `204` | 400, 401, 404, 409, 429 |
| PUT | `/api/user/change/password` | `PasswordChangeRequest` | `204` | 400, 401, 404, 429 |

### 3.1. Получить профиль

```bash
curl "$BASE_URL/api/user/me" \
  -H "Authorization: Bearer $ACCESS_TOKEN"
```

```json
{
  "userId": "11111111-1111-1111-1111-111111111111",
  "email": "student@example.test",
  "firstName": "Иван",
  "lastName": "Иванов"
}
```

Пароль, hash и refresh-токен не возвращаются.

### 3.2. Изменить профиль

Поля `email`, `firstName`, `lastName`; email должен быть валидным, имена — до 100 символов. Обязательность хотя бы одного поля и поведение пустых значений `[уточнить]`.

```bash
curl -i -X PUT "$BASE_URL/api/user/change/personal" \
  -H "Authorization: Bearer $ACCESS_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{
    "email": "new.student@example.test",
    "firstName": "Иван",
    "lastName": "Петров"
  }'
```

Успех `204`. Занятый email может дать `409`.

### 3.3. Сменить пароль

```bash
curl -i -X PUT "$BASE_URL/api/user/change/password" \
  -H "Authorization: Bearer $ACCESS_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{
    "lastPassword": "Strong123!",
    "newPassword": "NewStrong456!"
  }'
```

Оба поля обязательны, длина 8–20. Успех `204`; неверный текущий пароль — `400`.

Автоматический отзыв всех старых access-токенов после смены пароля в текущем коде не показан — `[уточнить]` для требований безопасности.

## 4. Courses

Все endpoint'ы требуют Bearer.

| Метод | Путь | Параметры/тело | Успех | Ошибки |
| --- | --- | --- | --- | --- |
| POST | `/api/courses` | `CreateCourseRequest` | `201 CoursesResponse` | 400, 401, 429 |
| GET | `/api/courses` | `title`, `page`, `size`, `sort` | `200 Page<CoursesResponse>` | 400, 401, 429 |
| GET | `/api/courses/{id}` | Path UUID | `200 CoursesResponse` | 400, 401, 403, 404, 429 |
| PUT | `/api/courses/{id}` | Path UUID, `UpdateCourseRequest` | `200 CoursesResponse` | 400, 401, 403, 404, 429 |
| DELETE | `/api/courses/{id}` | Path UUID | `204` | 401, 403, 404, 429 |

### 4.1. Создать курс

Поля:

- `title` — обязательный, 1–255 символов;
- `courseDescription` — необязательный, до 2000 символов.

```bash
curl "$BASE_URL/api/courses" \
  -H "Authorization: Bearer $ACCESS_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{
    "title": "Базы данных",
    "courseDescription": "Материалы и тесты к экзамену"
  }'
```

Успех `201`:

```json
{
  "courseId": "22222222-2222-2222-2222-222222222222",
  "title": "Базы данных",
  "courseDescription": "Материалы и тесты к экзамену"
}
```

Дубликат названия у того же пользователя обрабатывается как `400` по описанию контроллера; точный текст зависит от исключения/БД `[уточнить]`.

### 4.2. Список курсов

```bash
curl --get "$BASE_URL/api/courses" \
  -H "Authorization: Bearer $ACCESS_TOKEN" \
  --data-urlencode 'title=базы' \
  --data-urlencode 'page=0' \
  --data-urlencode 'size=10' \
  --data-urlencode 'sort=title,asc'
```

Возвращаются только курсы текущего пользователя.

Whitelist сортировки задан в `CoursesService`; неподдерживаемое поле даёт `400`. Актуальный список полей следует сверять с кодом перед добавлением клиентской сортировки.

### 4.3. Изменить курс

```bash
curl -X PUT "$BASE_URL/api/courses/$COURSE_ID" \
  -H "Authorization: Bearer $ACCESS_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{
    "title": "Базы данных — экзамен",
    "courseDescription": "Обновлённое описание"
  }'
```

Оба поля необязательны; `title`, если передан, имеет длину 1–255, описание — до 2000.

### 4.4. Удалить курс

```bash
curl -i -X DELETE "$BASE_URL/api/courses/$COURSE_ID" \
  -H "Authorization: Bearer $ACCESS_TOKEN"
```

Успех `204`. Связанные данные удаляются согласно текущим JPA-связям/БД; отдельная пользовательская migration note и полная матрица каскада `[уточнить]`.

## 5. Materials

Все endpoint'ы требуют Bearer.

| Метод | Путь | Параметры/тело | Успех | Ошибки |
| --- | --- | --- | --- | --- |
| POST | `/api/materials/upload` | Query `courseId`; multipart part `file` | `201 MaterialResponse` | 400, 401, 403, 404, 429 |
| GET | `/api/materials` | `courseId`, `page`, `size`, `sort` | `200 Page<MaterialResponse>` | 400, 401, 403, 404, 429 |
| GET | `/api/materials/{id}` | Path UUID | `200 MaterialResponse` | 400, 401, 403, 404, 429 |
| PUT | `/api/materials/change/{id}` | Path UUID, `ChangeFileNameRequest` | `200 MaterialResponse` | 400, 401, 403, 404, 429 |
| DELETE | `/api/materials/{id}` | Path UUID | `204` | 401, 403, 404, 429 |
| POST | `/api/materials/move` | `MoveMaterialsRequest` | `200 MaterialResponse[]` | 400, 401, 403, 404, 429 |
| DELETE | `/api/materials/bulk` | `BulkDeleteMaterialsRequest` | `204` | 400, 401, 403, 404, 429 |

### 5.1. Ограничения upload

- файл не должен быть пустым;
- размер — не более 50 МБ;
- принимаются PDF и DOCX;
- формат определяется по сигнатуре `%PDF` или ZIP-сигнатуре `PK\x03\x04`;
- максимум тела nginx — 50 МБ;
- слишком большой или неподдерживаемый файл обычно даёт `400`, а не `413/415`.

PPTX/TXT/Markdown принимаются ML-парсерами, но текущий backend upload их отклоняет.

### 5.2. Загрузить материал

```bash
curl "$BASE_URL/api/materials/upload?courseId=$COURSE_ID" \
  -H "Authorization: Bearer $ACCESS_TOKEN" \
  -F 'file=@./lecture.pdf'
```

Успех `201`:

```json
{
  "materialId": "33333333-3333-3333-3333-333333333333",
  "courseId": "22222222-2222-2222-2222-222222222222",
  "userId": "11111111-1111-1111-1111-111111111111",
  "title": "lecture.pdf",
  "typeMaterial": "PDF",
  "statusMaterial": "PROCESSING",
  "sourceUri": "<presigned-url>",
  "materialSize": 245760,
  "createdAt": "2026-12-18T12:00:00Z"
}
```

`materialSize` измеряется в байтах. Материал асинхронно переходит в `READY` или `ERROR`.

### 5.3. Получить материал

```bash
curl "$BASE_URL/api/materials/$MATERIAL_ID" \
  -H "Authorization: Bearer $ACCESS_TOKEN"
```

Ответ содержит `sourceUri` с presigned URL на 15 минут. Эта ссылка является отдельной capability: после выдачи она не требует Bearer JWT до истечения подписи.

В ответе списка `sourceUri` обычно `null`; для скачивания нужно запросить материал по ID.

### 5.4. Переименовать

```bash
curl -X PUT "$BASE_URL/api/materials/change/$MATERIAL_ID" \
  -H "Authorization: Bearer $ACCESS_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"title": "Лекция 01 — нормализация.pdf"}'
```

`title` обязателен и не должен быть пустым. Отдельного `@Size` нет, хотя колонка БД ограничена; максимальную безопасную длину `[уточнить]`.

### 5.5. Перенести материалы

```bash
curl -X POST "$BASE_URL/api/materials/move" \
  -H "Authorization: Bearer $ACCESS_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{
    "materialIds": ["33333333-3333-3333-3333-333333333333"],
    "targetCourseId": "44444444-4444-4444-4444-444444444444"
  }'
```

Backend проверяет владение исходными и целевым курсами. Список ID дедуплицируется.

### 5.6. Массово удалить

```bash
curl -i -X DELETE "$BASE_URL/api/materials/bulk" \
  -H "Authorization: Bearer $ACCESS_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{
    "materialIds": ["33333333-3333-3333-3333-333333333333"]
  }'
```

Успех `204`. Не каждый HTTP-клиент отправляет body с DELETE по умолчанию; в Axios используйте `apiClient.delete(url, { data: payload })`.

Для одиночного удаления backend также удаляет объект S3. Поведение при удалении курса и очистка всех связанных S3-объектов `[уточнить]`.

## 6. Tests

Все endpoint'ы требуют Bearer.

| Метод | Путь | Параметры/тело | Успех | Ошибки |
| --- | --- | --- | --- | --- |
| POST | `/api/tests` | `CreateTestRequest` | `201 TestsResponse` | 400, 401, 403, 404, 429, 500 |
| GET | `/api/tests` | `courseId`, `statusTest`, `page`, `size`, `sort` | `200 Page<TestsResponse>` | 400, 401, 403, 404, 429 |
| GET | `/api/tests/{id}` | Path UUID | `200 TestDTO` | 400, 401, 403, 404, 429 |
| GET | `/api/tests/{id}/questions` | Path UUID | `200 QuestionResponse[]` | 400, 401, 403, 404, 429 |
| DELETE | `/api/tests/{id}` | Path UUID | `204` | 401, 403, 404, 429 |

### 6.1. Создать тест

Тело:

| Поле | Правила |
| --- | --- |
| `courseId` | Обязательный UUID |
| `title` | Обязательный, до 255 символов |
| `difficulty` | `easy`, `medium`, `hard` |
| `materialIds` | Непустой список UUID |

```bash
curl "$BASE_URL/api/tests" \
  -H "Authorization: Bearer $ACCESS_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{
    "courseId": "22222222-2222-2222-2222-222222222222",
    "title": "Нормализация и транзакции",
    "difficulty": "medium",
    "materialIds": ["33333333-3333-3333-3333-333333333333"]
  }'
```

Успех `201`:

```json
{
  "testId": "55555555-5555-5555-5555-555555555555",
  "title": "Нормализация и транзакции",
  "statusTest": "CREATING",
  "difficulty": "MEDIUM",
  "amountQuestions": "0",
  "lastAttemptId": null,
  "lastGrade": null,
  "createdAt": "2026-12-18T12:00:00Z"
}
```

Backend ставит `CREATING` и отправляет задачу ML. После валидного результата статус меняется на `CREATED`, а `amountQuestions` содержит фактическое число вопросов строкой. При ошибке — `ERROR`.

Важные ограничения:

- `questionCount`, `mode` и `timeLimitMinutes` не поддерживаются;
- количество вопросов выбирает ML;
- материалы должны быть обработаны до осмысленной генерации, но единая серверная проверка `READY` в `TestsService.create` не показана;
- повторные UUID не дедуплицируются и могут вызвать ошибку связи `materials_test`;
- владение и принадлежность каждого `materialId` указанному курсу не проверяются текущим методом — это release risk.

### 6.2. Список тестов

```bash
curl --get "$BASE_URL/api/tests" \
  -H "Authorization: Bearer $ACCESS_TOKEN" \
  --data-urlencode "courseId=$COURSE_ID" \
  --data-urlencode 'statusTest=CREATED' \
  --data-urlencode 'page=0' \
  --data-urlencode 'size=10' \
  --data-urlencode 'sort=createdAt,desc'
```

`statusTest` query принимает имя enum в верхнем регистре: `CREATING`, `CREATED`, `PASSED`, `ERROR`.

Разрешённые поля сортировки:

```text
testId, title, statusTest, difficulty, courseId, createdAt
```

В ответах difficulty сериализуется как `EASY`, `MEDIUM`, `HARD`, хотя запрос создания принимает lower-case. Это асимметрия контракта.

### 6.3. Получить вопросы

```bash
curl "$BASE_URL/api/tests/$TEST_ID/questions" \
  -H "Authorization: Bearer $ACCESS_TOKEN"
```

```json
[
  {
    "questionId": "66666666-6666-6666-6666-666666666666",
    "questionOrder": 1,
    "type": "single_choice",
    "text": "Какая форма устраняет частичные функциональные зависимости?",
    "options": ["1NF", "2NF", "3NF", "BCNF"]
  },
  {
    "questionId": "77777777-7777-7777-7777-777777777777",
    "questionOrder": 2,
    "type": "open_answer",
    "text": "Как называется свойство атомарности транзакции?",
    "options": null
  }
]
```

`answerKey`, `sourceChunkId`, `correct_index`, `correct_indexes` и `reference_answer` здесь не возвращаются.

Фактическое значение `options` для открытого вопроса — `null` или `[]` — зависит от mapper; `[уточнить]`. Клиент должен принимать оба варианта.

### 6.4. Удалить тест

```bash
curl -i -X DELETE "$BASE_URL/api/tests/$TEST_ID" \
  -H "Authorization: Bearer $ACCESS_TOKEN"
```

Успех `204`. Повторное удаление обычно завершится `404`.

## 7. Attempts

| Метод | Путь | Назначение | Успех | Ошибки |
| --- | --- | --- | --- | --- |
| POST | `/api/tests/{testId}/attempts` | Отправить ответы на проверку | `202 SubmitAttemptResponse` | 400, 401, 403, 404, 409, 429 |
| GET | `/api/attempts/{attemptId}` | Статус и результат | `200 AttemptResponse` | 400, 401, 404, 429 |

Оба endpoint'а требуют Bearer.

### 7.1. Отправить попытку

Тело:

```json
{
  "answers": [
    {
      "questionId": "66666666-6666-6666-6666-666666666666",
      "student_answer": {"index": 1}
    },
    {
      "questionId": "88888888-8888-8888-8888-888888888888",
      "student_answer": {"indexes": [0, 2]}
    },
    {
      "questionId": "77777777-7777-7777-7777-777777777777",
      "student_answer": {"text": "Atomicity"}
    }
  ]
}
```

`student_answer` должен содержать ровно одно поле:

| Тип вопроса | Поле |
| --- | --- |
| `single_choice` | `index` |
| `multi_choice` | `indexes` |
| `open_answer` | `text` |

Проверки backend:

- вопрос должен принадлежать тесту;
- один вопрос нельзя передать дважды;
- индексы должны входить в диапазон options;
- `indexes` не должен содержать дубликаты и `null`;
- тип ответа должен соответствовать типу вопроса.

`answers` обязателен, но Bean Validation проверяет только `@NotNull`: пустой список формально может пройти controller и затем вызвать ошибку в асинхронном ML-контуре. Клиент должен отправлять хотя бы один ответ.

```bash
curl "$BASE_URL/api/tests/$TEST_ID/attempts" \
  -H "Authorization: Bearer $ACCESS_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{
    "answers": [
      {
        "questionId": "66666666-6666-6666-6666-666666666666",
        "student_answer": {"index": 1}
      }
    ]
  }'
```

Успех `202`:

```json
{
  "attemptId": "99999999-9999-9999-9999-999999999999"
}
```

Тест должен иметь статус `CREATED`; иначе `409`.

Idempotency key нет. Повторный и параллельный POST создают новые попытки; это подтверждённый RACE-01. Клиенту следует блокировать повторную отправку, но серверная идемпотентность всё равно требуется.

### 7.2. Получить результат

```bash
curl "$BASE_URL/api/attempts/$ATTEMPT_ID" \
  -H "Authorization: Bearer $ACCESS_TOKEN"
```

Во время проверки:

```json
{
  "attemptId": "99999999-9999-9999-9999-999999999999",
  "testId": "55555555-5555-5555-5555-555555555555",
  "status": "processing",
  "startedAt": "2026-12-18T12:05:00Z",
  "finishedAt": null,
  "scorePct": null,
  "grade": null,
  "answers": []
}
```

После завершения:

```json
{
  "attemptId": "99999999-9999-9999-9999-999999999999",
  "testId": "55555555-5555-5555-5555-555555555555",
  "status": "finished",
  "startedAt": "2026-12-18T12:05:00Z",
  "finishedAt": "2026-12-18T12:05:20Z",
  "scorePct": 100.0,
  "grade": 5,
  "answers": [
    {
      "answerId": "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
      "questionId": "66666666-6666-6666-6666-666666666666",
      "studentAnswer": {"index": 1},
      "isCorrect": true,
      "correctAnswer": {
        "correct_index": 1,
        "explanation": "2NF устраняет частичные зависимости неключевых атрибутов."
      },
      "score": 1.0,
      "feedback": "Ответ верный."
    }
  ]
}
```

Примечания:

- `status` принимает `processing` и `finished`; отдельного `error` в методе нет;
- `scorePct` — процент, `grade` — оценка 2–5;
- `score` отдельного ответа — 0–1;
- `studentAnswer` в ответе называется camelCase, хотя запрос использует `student_answer`;
- `correctAnswer` для choice содержит `correct_index`/`correct_indexes`, для open — `reference_answer` и опционально `explanation`;
- чужая попытка возвращает `404`;
- polling-интервал и максимальное время ожидания не заданы серверным контрактом — `[уточнить]`.

## 8. Summary

### GET `/api/summary`

Возвращает статистику текущего пользователя по тестам его курсов. Параметров нет, требуется Bearer.

```bash
curl "$BASE_URL/api/summary" \
  -H "Authorization: Bearer $ACCESS_TOKEN"
```

Успех `200`:

```json
[
  {
    "title": "Нормализация и транзакции",
    "percentOfCorrect": null,
    "maxScoreTest": 100.0,
    "passed": true,
    "numberOfAttempts": 2,
    "avgPercentTest": 83.5,
    "bestPercentTest": 100.0,
    "percentPassedAttempts": 50.0,
    "dynamics": 17.0,
    "attempts": [
      {
        "attemptId": "99999999-9999-9999-9999-999999999999",
        "score": 100.0,
        "questions": [
          {
            "questionId": "66666666-6666-6666-6666-666666666666",
            "text": "Какая форма устраняет частичные функциональные зависимости?",
            "difficultyQuestion": 0,
            "correct": true,
            "score": 1.0
          }
        ]
      }
    ]
  }
]
```

В примере показаны только подтверждённые DTO-поля; `percentOfCorrect` присутствует в `SummaryTest`, но не заполняется текущим `SummaryService` и поэтому может быть `null`.

Имя boolean-поля `isPassed` после Jackson-сериализации может быть `passed`; frontend принимает оба варианта. Аналогично `isCorrect` может сериализоваться как `correct`. Канонический JSON следует зафиксировать в OpenAPI — `[уточнить]`.

Порог пройденного теста в backend — лучший результат не ниже 60%. Это не то же самое, что UI-правило «оценка ≥3», поэтому расхождение следует учитывать при проверке.

Ошибки: `401`, `429`, возможен `500` при ошибке агрегации. Пустая статистика — `200 []`.

## 9. Справочник типовых ошибок

| HTTP | Примеры сообщений/условий из кода |
| --- | --- |
| 400 | `Email is required`; `Password can be bigger than 8 and less than 20`; `Invalid ID format. Must be a UUID`; `File is empty`; `File is too large`; `The type of file can be DOCX or PDF`; `Question answered more than once`; `Student answer must contain exactly one of index, indexes or text` |
| 401 | `Authentication required`; `Refresh token is null`; `Token revoked`; `Token expired`; `This email doesn't exist`; `Password is incorrect` |
| 403 | `This course is not yours`; `This file is not yours`; `Access denied` |
| 404 | `Invalid file id`; `Course not found`; `Test not found`; `Attempt not found` или текст соответствующего исключения |
| 409 | `Email already registered`; тест не находится в `CREATED` |
| 429 | `Too many requests. Please try again later.` + `Retry-After` |
| 500 | Текст необработанного исключения; внутренние детали не должны считаться стабильным публичным API |

## 10. Ограничения документации

- Примеры ответов собраны из Java DTO и frontend-адаптеров; перед публикацией их нужно прогнать против живого OpenAPI.
- В репозитории нет версионированного `openapi.yaml`.
- Часть Wiki устарела и описывает нереализованные cookie-сессии, `/api/v1`, общие error codes и ограничения файлов.
- Для production endpoint'ов действует rate limit; массовые примеры следует запускать с паузами.
- Не используйте реальные токены, учебные материалы и пользовательские данные в issue или публичных примерах.
