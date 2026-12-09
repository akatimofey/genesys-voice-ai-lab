# Genesys Voice AI Lab

[English](README.md) · [Українська](README.uk.md) · [Русский](README.ru.md)

Лабораторний сервіс на Python з’єднує Genesys Cloud CX Audio Connector із провайдерами голосового зв’язку в реальному часі. Для запуску в LOCAL достатньо синтетичних даних. OpenAI Realtime є першим кандидатом для дозволеного дзвінка в DEV Sandbox.

## Можливості й архітектура

Один сервіс приймає підписані WebSocket-підключення AudioHook, обробляє пробу активації й двосторонній потік PCMU 8 кГц, керує відтворенням і повертає результат до Architect. Architect відповідає за маршрутизацію після завершення сесії. У проєкті є адаптери OpenAI Realtime, OpenAI GPT-Live, ElevenLabs Realtime, Google Gemini Live і xAI Grok Voice. Підтримка функцій і показників використання залежить від адаптера. [Архітектура](docs/ARCHITECTURE.md)

## Запуск у LOCAL

Потрібні Python 3.12, uv і PowerShell 7. Запустіть команди з кореня репозиторію.

~~~powershell
uv sync --locked
./scripts/New-LocalFixture.ps1
$env:PYTHONPATH = 'src'
./.venv/Scripts/python -m voice_ai_lab --config .tools/local-smoke/host.toml
~~~

Перевірте `http://127.0.0.1:8080/healthz`. Інструкції для Linux, налаштування профілів, запуск Docker Compose та діагностика наведені в посібнику. [Посібник оператора](docs/uk/GUIDE.md)

## Конфігурація, DEV і безпека

Приклади конфігурації охоплюють LOCAL та перший дзвінок OpenAI в DEV. Реальні ключі залишаються в затвердженому сховищі. Data Actions, MCP і зведення розмов вимкнені в обох початкових профілях. Розгортання DEV, активація Audio Connector, публікація сценарію й тестовий дзвінок потребують дозволу власника. [Приклад LOCAL](config/local.example.toml) · [Приклад OpenAI DEV](config/openai-dev.example.toml) · [План розгортання](docs/DEPLOYMENT_PLAN.md) · [Контракт Architect](docs/ARCHITECT_CONTRACT.md) · [Аудит безпеки](docs/SECURITY_AUDIT.md)

## Стан перевірки

Це альфа-кандидат для лабораторії. Локальні перевірки використовують синтетичний звук і тестові аналоги провайдерів. Роботу в реальній організації Genesys, доступ у провайдерів і розгорнутий контейнер перевіряють окремо. Публічне розповсюдження залежить від схвалення походження коду й вибору ліцензії власником.
