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

## Графики криптовалют

`/crypto` открывает последний выбранный график чата. При первом запуске это
BTC/USDT за сутки. Можно указать только монету (`/crypto ETH`), добавить
период (`/crypto SOL 7d`) или задать все параметры (`/crypto SOL 30d candles`).

В личке нажмите на тикер, чтобы сменить монету. Кнопки под графиком выбирают
период (24 часа, 7, 30 или 365 дней). Тумблер «Свечи» меняет вид основной монеты. Проведите пальцем
по свече, чтобы увидеть цены открытия, максимума, минимума и закрытия.
В группах те же настройки меняются кнопками под картинкой. Выбор общий для
участников чата и сохраняется после перезапуска бота.

Доступны BTC, ETH, SOL, GRAM (также TON), BNB, XRP и DOGE в паре с USDT.
Источник — Binance Spot, время — UTC. Для первых трёх периодов используются часовые,
шестичасовые и суточные свечи соответственно. Последняя свеча ещё формируется.
Кнопка обновления запрашивает котировки, кеш биржевых данных действует 30 секунд.

«± Линии» добавляет или убирает монеты для сравнения. Все линии начинаются
с 0% от цены открытия периода. Легенда показывает итог каждого актива.
В режиме свечей дополнительные монеты остаются линиями.

Нажмите «Свои даты» и ответьте на запрос бота, например `01.03.2025 31.03.2025`.
График обновится в исходном сообщении. Можно также открыть новый график командой
`/crypto range 2025-03-01 2025-03-31`. Обе даты включены, границы проходят по UTC.
Для длинных интервалов бот объединяет биржевые свечи. Список сравнения и даты
запоминаются для чата вместе с основной монетой и видом графика.
