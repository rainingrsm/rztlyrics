# Контракт v0

Префикс `/api/v1`, документация `/api/docs`, схема `/api/openapi.json`.
Маршруты проектов и заданий пока возвращают 501 `NOT_IMPLEMENTED`. Ниже их целевые
ответы. Авторизация реализована отдельно.

## Аккаунт

| Метод / путь после префикса | Успешный ответ |
| --- | --- |
| POST /auth/register | 201 `{username}` |
| POST /auth/login | 200 `{username}` |
| GET /auth/session | 200 `{username}` |
| POST /auth/logout | 200 `{ok:true}` |

Вход и регистрация принимают JSON `{username,password}`. Логин содержит 3–32 латинские
буквы, цифры, точки, дефисы или подчёркивания и хранится в нижнем регистре. При
регистрации пароль содержит 6–64 символа. При входе также принимаются ранее
созданные пароли длиной до 128 символов. Для POST передаётся `X-RZT-Auth: 1`. Сессия хранится
на сервере, а браузер получает cookie `rzt_account` с `HttpOnly`, `SameSite=Strict`
и сроком семь дней. На HTTPS включается существующая настройка
`SESSION_COOKIE_SECURE=true`. Выход отзывает сессию. Без активной сессии GET
возвращает 401. Дубликат логина при регистрации возвращает 409.

## Проекты и задания

| Метод / путь после префикса | Успех | Исполнитель |
| --- | --- | --- |
| POST /projects | 201 Project | B1 |
| POST /projects/{id}/audio | 200 Project; multipart `file` | B1 |
| GET /projects/{id} | 200 Project | B1 |
| PUT /projects/{id}/lyrics | 200 Project; тело style+lines | B1 |
| GET /projects/{id}/audio | 200/206 аудио, Range | B1 |
| POST /projects/{id}/renders | 202 `{job_id,status:"queued"}` | B2 |
| GET /jobs/{id} | 200 Job | B2 |
| GET /jobs/{id}/video | 200/206 MP4; `?download=1` attachment | B2 |
| GET /health | 200, жив ли процесс API | B2 |
| GET /version | 200, версия/commit/stage | B2 |

Project: `id`, `style:"brat"`, `duration_ms:null|int`, `audio_url:null|string`,
`lines:LyricLine[]`, `latest_job_id:null|string`, `revision:int`.
Значение `"brat"` в API v0 соответствует белому тексту на чёрном фоне.
Job: `id`, `project_id`, `status`, `video_url:null|string`, `error:null|ErrorDetail`.
Статусы: `queued → running → succeeded|failed`. ErrorDetail: `code`, `message`, `field` (может быть null).
URL возвращает API; клиент не собирает файловый путь.

```json
{
  "style": "brat",
  "lines": [
    {"id": "line-1", "text": "Проверяем первый кадр", "start_ms": 1000, "end_ms": 3500},
    {
      "id": "line-2",
      "text": "Здесь следующая строка",
      "word_timings": [
        {"start_ms": 4000, "end_ms": 4600},
        {"start_ms": 4600, "end_ms": 5800},
        {"start_ms": 5800, "end_ms": 7000}
      ]
    }
  ]
}
```

Черновик может содержать пустой массив и null-тайминги. ID строк уникальны,
не состоят только из пробелов и содержат до 64 символов. Текст может повторяться.

Рендер принимает интервал всей строки (минимум 100 мс) или `word_timings`
с интервалом на каждое слово в порядке текста (минимум 40 мс). Отдельный знак
пунктуации относится к соседнему слову. Если заполнен хотя бы один тайминг слова,
перед рендером нужны все интервалы слов. Пропущенные границы строки выводятся
из первого и последнего слова. Явные границы строки должны включать интервалы слов.
Интервалы упорядочены, не пересекаются и лежат в пределах аудио. UI показывает
секунды, API принимает целые миллисекунды, точность ASS составляет 10 мс.

Ошибка: `{"error":{"code":"INVALID_TIMING","message":"...","field":"lines[1].end_ms"}}`.
401 не используется для раскрытия чужого проекта: чужой/неизвестный ID - 404.
413 размер, 415 формат, 422 данные, 409 активный job, 429 лимит, 503 очередь.
Конкретные error codes фиксируются в PR реализации; UI всегда умеет показать message.

Перед render F2 ждёт успешного PUT. Снимок содержит audio identity, revision, style,
duration и lines. Изменение draft не меняет уже запущенный job. Замена аудио с разметкой
в v0 предлагает новый проект. При ошибке polling повторять GET того же job, не POST render.
Сессии, права, snapshot, атомарность очереди, Range и сохранение реализуются отдельно.

Контракт renderer: `render_video(spec, audio_path, output_path) -> RenderResult`.
Тестовый JSON: tests/fixtures/render-spec.json (точное имя сверяйте в fixtures README).
DTO API преобразуется в RenderSpec явным адаптером B2, без передачи ORM-объектов в очередь.
