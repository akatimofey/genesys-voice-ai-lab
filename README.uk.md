# Genesys Voice AI Lab

[English](README.md) · [Українська](README.uk.md) · [Русский](README.ru.md)

Незалежна експериментальна лабораторія для інженерів Genesys Cloud CX. Один Python-сервіс і Docker-образ підтримують шість голосових адаптерів для синтетичних дзвінків у Sandbox. Production-кваліфікація належить до окремого етапу. Перші пріоритети DEV — OpenAI Realtime й ElevenLabs Realtime.

## Можливості й архітектура

Один сервіс приймає підписані WebSocket-підключення AudioHook, обробляє пробу активації й двосторонній потік PCMU 8 кГц, керує відтворенням і повертає результат до Architect. Architect відповідає за маршрутизацію після завершення сесії. У проєкті є адаптери OpenAI Realtime, OpenAI GPT-Live, ElevenLabs Realtime, Google Gemini Live, xAI Grok Voice і Phonic AI. Підтримка функцій і показників використання залежить від адаптера. [Архітектура](docs/ARCHITECTURE.md)

## Запуск у LOCAL

Потрібні Python 3.12, uv і PowerShell 7. Запустіть команди з кореня репозиторію.

~~~powershell
uv sync --locked
./scripts/New-LocalFixture.ps1 -Unified
$env:PYTHONPATH = 'src'
./.venv/Scripts/python -m voice_ai_lab --config .tools/local-smoke/host.toml
~~~

Перевірте `http://127.0.0.1:8080/healthz`. Інструкції для Linux, налаштування профілів, запуск Docker Compose та діагностика наведені в посібнику. [Посібник оператора](docs/uk/GUIDE.md)

## Конфігурація, DEV і безпека

Для LOCAL згенеруйте синтетичний профіль. Для DEV скопіюйте TOML із шістьма профілями, додайте ключі лише вибраних провайдерів і перевірте налаштування через `--check-config`. Architect перемикає профіль між дзвінками за допомогою `AI_PROFILE`. Ключі, адреси й дозволи інструментів належать конфігурації сервера. [LOCAL](config/unified-local.example.toml) · [DEV](config/multi-provider.example.toml) · [Compose](docs/DEPLOYMENT_PLAN.md) · [Посібник Architect](docs/ARCHITECT_QUICKSTART.md)

## Стан перевірки

LOCAL-перевірки використовують синтетичні дзвінки й тестові транспорти. Активація в Genesys, доступ до моделей, якість аудіо й вартість потребують окремої DEV-перевірки. [DEV](docs/LIVE_COMPARISON.md) · [Release](docs/RELEASE_NOTES.md)
