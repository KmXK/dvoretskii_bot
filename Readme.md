# Dvoretskii Bot

## Команда `/settings`

Тонкая настройка бота по чатам: chat-admin'ы включают/выключают группы функций, global-admin'ы менеджат глобальные роли (см. `docs/settings.md`). Та же страница доступна в web — `/settings`.

## Сервисы

| Сервис | Описание |
|--------|----------|
| `bot` | Telegram бот (Python) |
| `web` | Mini App (React + Vite, порт 5173) |
| `telegram-api` | Локальный Telegram Bot API |
| `caddy` | HTTPS reverse proxy (Let's Encrypt) — только прод |
| `localhost.run` | HTTPS туннель — только dev |
| `fluentbit` | Логирование в Yandex Cloud — только прод |

## Быстрый старт

```bash
cp example.env .env
# заполни .env
```

### Dev (локальная разработка)
```bash
make dev                              # запустить web + bore, покажет URL
make logs-dev                         # логи
```

Для корректной работы HTTPS туннеля через localhost.run для тестирования миниаппы нужно включить чек "Enable host networking" для Docker Desktop (актуально для Windows)

#### Стабильный URL туннеля (опционально, но удобно)

По умолчанию `localhost.run` выдаёт случайный `*.lhr.life` URL при каждом
переподключении — приходится каждый раз делать `/setdomain` в BotFather. Чтобы
URL был стабильным, привяжи персональный SSH-ключ:

```bash
# 1. Сгенерь отдельный ключ под туннель (не используй основной ~/.ssh/id_*)
ssh-keygen -t ed25519 -N "" -f scripts/tunnel-key/id_ed25519 -C "dvoretskii-bot-tunnel"

# 2. Заведи аккаунт на https://admin.localhost.run/ (через email/google) и
#    добавь публичную часть scripts/tunnel-key/id_ed25519.pub в раздел SSH
#    Keys. Важно: ключ должен быть привязан к АККАУНТУ — просто залить .pub
#    в анонимную форму недостаточно, в логах увидишь "authenticated as
#    anonymous user" и URL будет каждый раз новый.

# 3. make dev — в логах localhost-run увидишь свой постоянный URL.
#    Один раз делаешь /setdomain в BotFather — и забываешь.
```

Папка `scripts/tunnel-key/` в gitignore, ключ остаётся локально. Если ключа
нет — `make dev` работает как раньше (анонимный режим, случайный URL).

### Prod

На новой VM используется `compose.yaml`; инструкция — [DEPLOYMENT.md](DEPLOYMENT.md).
Успешный push в `master` автоматически обновляет `/home/deploy/dvoretskii`.

```bash
bash scripts/deploy-vm.sh
```

Для старой конфигурации Yandex Cloud:

```bash
make prod         # запустить
make logs         # логи
```

### Остановить
```bash
make down
```

## Переменные окружения

```bash
# Обязательные
TELEGRAM_BOT_TOKEN=     # от BotFather
TELEGRAM_API_ID=        # my.telegram.org
TELEGRAM_API_HASH=      # my.telegram.org

# Prod (Caddy)
DOMAIN=                 # tg.example.com
ACME_EMAIL=             # email@example.com
```

## Без make

```bash
# Dev
docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d

# Prod
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d
```

## Истории группы при смене аватарки

Включи «Трекеры» → «Истории об аватарках» в настройках
супергруппы. Команды доступны администраторам чата, назначенным в настройках
Дворецкого, и глобальным администраторам бота.

- `/ava_watch Мартин` или `/ava_watch @username` запоминает текущую видимую
  аватарку знакомого боту участника. Через две секунды бот удаляет команду и
  свой ответ «Ок». Для этого ему нужно право удаления сообщений.
- Дворецкий проверяет фото каждые пять минут. Если появилось новое доступное
  фото, он публикует полароид с подписью «🎉 У Мартина новая ава! 🥳».
  Скрытое или удалённое фото пропускается. Подписки сохраняются в базе бота.
- `/stories_test` публикует в историях текущей группы настоящий тест на 24 часа
  с аватаркой отправителя и пометкой «Тест». Если фото скрыто, используется
  карточка с инициалом. Тест расходует один слот историй группы.

Для публикации нужен пользовательский аккаунт с правом «Публиковать истории»
в супергруппе, которой уже доступны истории по бустам. В `.env` укажи
`STORIES_SESSION_PATH=/telethon-session/stories-admin.session`. При первом
запуске из каталога развёртывания авторизуй этот аккаунт в отдельной сессии
интерактивной командой (используй тот же Compose-файл, что и у бота):

```sh
docker compose run --rm --no-deps bot python -m steward.group_stories
```

Введи в терминале номер аккаунта, код Telegram и пароль двухэтапной проверки,
если он включён. Файл сессии остаётся в томе `/telethon-session` и даёт доступ
к аккаунту. После применения настройки к контейнеру проверь `/stories_test`
в нужной группе.
