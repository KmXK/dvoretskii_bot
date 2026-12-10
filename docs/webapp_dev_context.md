# Контекст для разработки Web App (Telegram Mini App)

### Telegram Web App SDK

Вебап подключает Telegram SDK через npm-пакет `@twa-dev/sdk`. Он сам создаёт `window.Telegram.WebApp` и регистрирует обработчик событий от клиента Telegram.

```jsx
import WebApp from '@twa-dev/sdk';

WebApp.ready();
WebApp.expand();
WebApp.MainButton.setText('Готово').show();
```

## Стек бэкенда (steward/)

| Технология                | Назначение                     |
| ------------------------- | ------------------------------ |
| python-telegram-bot       | Telegram Bot API (НЕ aiogram)  |
| Telethon                  | Операции с каналами/форвардами |
| dacite + dataclasses      | Модели данных                  |
| SplitJsonStorage (db.json и db2.json) | Хранилище данных               |

### Бэкенд фичи

Telegram-команда и HTTP-маршруты регистрируются в [каталоге](../steward/features/catalog.py). HTTP-адаптер фичи подключается при создании [aiohttp-приложения](../steward/api/server.py). Структуру пакета и порядок добавления фичи см. в [правилах разработки](../CONTRIBUTING.md).

Данные Mini App читает через API. На стороне Python список коллекций определён в [Database](../steward/data/models/db.py), операции чтения и сохранения предоставляет [Repository](../steward/data/repository.py).

## Связь бота и Web App

### Как бот открывает Mini App

Файл `steward/helpers/webapp.py`:

1. **В личных сообщениях** — кнопка с `WebAppInfo(url=WEB_APP_URL)` (открывает внутри Telegram)
2. **В группах** — deep link `https://t.me/{bot_username}/{app_name}?startapp={chat_id}`
3. **Inline-режим** — кнопка `InlineQueryResultsButton` с `WebAppInfo`

### Переменные окружения для Mini App

| Переменная           | Описание                    | Пример                |
| -------------------- | --------------------------- | --------------------- |
| `WEB_APP_URL`        | Прямой HTTPS URL приложения | `https://example.com` |
| `WEB_APP_SHORT_NAME` | Имя Mini App в BotFather    | `dvoretskiy_webapp`   |
| `DOMAIN`             | Домен для Caddy (prod)      | `example.com`         |

### Коммуникация бот ↔ webapp

Клиент вызывает REST API через [client.js](../web/src/api/client.js). По имени фичи команда `make context FEATURE=todo` показывает HTTP-адаптер и страницу клиента. Пути, методы и поля ответов определены в адаптере. Например, для профиля это [me/http.py](../steward/features/me/http.py), для заявок — [feature_request/http.py](../steward/features/feature_request/http.py).

Сервер проверяет подпись Telegram `initData` и срок её действия в [модуле авторизации](../steward/api/auth.py).

**WebSocket:**
- `GET /ws/poker` — WebSocket для покерных комнат в реальном времени
  - Авторизация только через Telegram `initData` (HMAC валидация на сервере); `userId` из клиента не используется
  - При разрыве WS (сворачивание приложения и т.д.) игрок не удаляется из комнаты сразу — действует grace period 60 сек
  - Во время grace period: auto-fold если ход игрока, пауза игры для bot-only комнат
  - При реконнекте в пределах grace period: восстановление соединения, снятие sitting_out, возобновление игры
  - Валюта комнаты: обычные фишки или режим `playForMonkeys`
  - Для `playForMonkeys`: при входе в комнату выполняется обмен по фиксированному курсу `1 🐵 = 10 chips`, buy-in = `startChips / 10`
  - В monkey-режиме `startChips` на сервере нормализуется до кратного 10
  - При выходе из monkey-комнаты оставшиеся фишки конвертируются обратно в обезьянки по тому же курсу
  - Переключение режима валюты после создания комнаты запрещено (чтобы не менять условия для уже вошедших игроков)
  - Автоматическое увеличение блайндов: включено по умолчанию, интервал 1–30 мин (default 5). Уровни: 1x, 1.5x, 2x, 3x, 5x, 7.5x, 10x, 15x, 20x, 30x, 50x, 100x от базовых блайндов. При увеличении broadcast `blinds_increased`. Состояние сбрасывается при окончании игры
  - Объяснение результатов (showdown): кнопка «Почему?» в блоке результатов раскрывает подробности — описание руки каждого игрока (`description` из `_hand_description`), лучшие 5 карт, сравнение комбинаций и причина победы/поражения

## Инфраструктура

Команды запуска и конфигурация текущего сервера описаны в [инструкции по развёртыванию](../DEPLOYMENT.md). Сервисы и порты определены в [compose.yaml](../compose.yaml).

## Соглашения по коду

Формат JSON-ответа задаёт HTTP-адаптер конкретной фичи. Например, модели совместных счетов описаны в [bill_v2.py](../steward/data/models/bill_v2.py), а представление для Mini App и маршруты — в [bills/http.py](../steward/features/bills/http.py).

### JavaScript/React (фронтенд)

- JSX (не TypeScript)
- Функциональные компоненты + хуки (`useState`, `useEffect`, `useRef`)
- Tailwind CSS для стилей (utility-first, никаких отдельных CSS-файлов для компонентов)
- Компоненты в `web/src/components/`, страницы в `web/src/pages/`
- Пользовательский интерфейс Web App по умолчанию на русском языке

## Стек UI-библиотек

| Библиотека         | Назначение                                                         |
| ------------------ | ------------------------------------------------------------------ |
| **Tailwind CSS**   | Utility-first CSS — весь стиль через классы в JSX                  |
| **Radix UI**       | Headless UI-примитивы (Dialog, Tabs, DropdownMenu, Tooltip и т.д.) |
| **Framer Motion**  | Анимации: переходы экранов, казино-механики, микроинтерактив       |
| **React Router**   | Клиентский роутинг между экранами                                  |
| **Recharts**       | Графики и диаграммы (BarChart, LineChart, PieChart)                |
| **TanStack Table** | Headless таблицы: сортировка, фильтрация, пагинация                |

### Как использовать стек

**Tailwind** — основной способ стилизации:

```jsx
<div className='bg-zinc-900 rounded-xl p-4 hover:bg-zinc-800 transition-colors'>
    <h2 className='text-white text-lg font-bold'>Title</h2>
    <p className='text-zinc-400 text-sm'>Secondary text</p>
</div>
```

**Radix UI** — логика + Tailwind стили:

```jsx
import * as Dialog from '@radix-ui/react-dialog';

<Dialog.Root>
    <Dialog.Trigger className='bg-green-500 text-black px-4 py-2 rounded-full font-semibold'>Open</Dialog.Trigger>
    <Dialog.Portal>
        <Dialog.Overlay className='fixed inset-0 bg-black/60' />
        <Dialog.Content className='fixed top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2 bg-zinc-900 rounded-xl p-6'>
            <Dialog.Title className='text-white text-lg font-bold'>Modal</Dialog.Title>
        </Dialog.Content>
    </Dialog.Portal>
</Dialog.Root>;
```

**Framer Motion** — анимации:

```jsx
import { motion } from 'framer-motion';

<motion.div
    initial={{ opacity: 0, y: 20 }}
    animate={{ opacity: 1, y: 0 }}
    exit={{ opacity: 0, y: -20 }}
    transition={{ duration: 0.3 }}
    className='bg-zinc-800 rounded-xl p-4'
>
    Animated content
</motion.div>;
```

### Структура фронтенда

Клиент запускается из [main.jsx](../web/src/main.jsx). Маршруты и страницы собраны в [App.jsx](../web/src/App.jsx). Общие компоненты лежат в [components](../web/src/components/), авторизация и настройки интерфейса — в [context](../web/src/context/).

### Казино

[CasinoPage](../web/src/pages/CasinoPage.jsx) показывает игры и баланс. Сервер хранит баланс и начисляет бонусы через [API казино](../steward/casino/http.py). Правила выплат собраны в [описании экономики](casino_economy.md).

### Стиль UI — ориентир Spotify

- Тёмная тема как основа: `bg-zinc-950` / `bg-zinc-900` / `bg-zinc-800`
- Акцентный зелёный (`green-500` = `#22c55e`) для ключевых действий
- Белый текст (`text-white`), приглушённый серый (`text-zinc-400`) для вторичного
- Скруглённые карточки (`rounded-xl`), чистые плоские поверхности
- Крупная типографика для заголовков (`text-2xl font-bold`), компактная для списков
- Плавные анимации через Framer Motion и `transition-*` Tailwind-утилиты
- Минимализм: много воздуха, нет лишних рамок и декора
- Мобильное окружение (Telegram) — `user-scalable=no`, `touch-action: none`
- Адаптивность для мобильных экранов обязательна

## Полезные ссылки

- [Telegram Mini Apps Docs](https://core.telegram.org/bots/webapps)
- [@twa-dev/sdk](https://github.com/twa-dev/sdk)
- [Tailwind CSS Docs](https://tailwindcss.com/docs)
- [Radix UI Docs](https://www.radix-ui.com/primitives/docs)
- [Framer Motion Docs](https://motion.dev/docs/react-quick-start)
- [React Router Docs](https://reactrouter.com/)
- [Recharts Docs](https://recharts.org/)
- [TanStack Table Docs](https://tanstack.com/table)
- [python-telegram-bot Docs](https://docs.python-telegram-bot.org/)
- [Vite Docs](https://vite.dev/)
