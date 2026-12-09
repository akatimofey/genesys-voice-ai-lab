# Genesys Voice AI Lab

[English](README.md) · [Українська](README.uk.md) · [Русский](README.ru.md)

Лабораторный сервис на Python соединяет Genesys Cloud CX Audio Connector с голосовыми провайдерами реального времени. Для запуска в LOCAL достаточно синтетических данных. OpenAI Realtime выбран первым кандидатом для разрешённого звонка в DEV Sandbox.

## Возможности и архитектура

Один сервис принимает подписанные WebSocket-подключения AudioHook, обрабатывает проверку активации и двусторонний поток PCMU 8 кГц, управляет воспроизведением и возвращает результат в Architect. Architect отвечает за маршрутизацию после завершения сессии. В проекте есть адаптеры OpenAI Realtime, OpenAI GPT-Live, ElevenLabs Realtime, Google Gemini Live и xAI Grok Voice. Поддержка функций и показателей использования зависит от адаптера. [Архитектура](docs/ARCHITECTURE.md)

## Запуск в LOCAL

Нужны Python 3.12, uv и PowerShell 7. Выполните команды из корня репозитория.

~~~powershell
uv sync --locked
./scripts/New-LocalFixture.ps1
$env:PYTHONPATH = 'src'
./.venv/Scripts/python -m voice_ai_lab --config .tools/local-smoke/host.toml
~~~

Проверьте `http://127.0.0.1:8080/healthz`. Инструкции для Linux, настройка профилей, запуск Docker Compose и диагностика собраны в руководстве. [Руководство оператора](docs/ru/GUIDE.md)

## Конфигурация, DEV и безопасность

Примеры конфигурации охватывают LOCAL и первый звонок OpenAI в DEV. Реальные ключи хранятся в утверждённом хранилище. Data Actions, MCP и сводки разговора выключены в обоих начальных профилях. Развёртывание DEV, активация Audio Connector, публикация сценария и тестовый звонок требуют разрешения владельца. [Пример LOCAL](config/local.example.toml) · [Пример OpenAI DEV](config/openai-dev.example.toml) · [План развёртывания](docs/DEPLOYMENT_PLAN.md) · [Контракт Architect](docs/ARCHITECT_CONTRACT.md) · [Аудит безопасности](docs/SECURITY_AUDIT.md)

## Состояние проверки

Это альфа-кандидат для лаборатории. Локальные проверки используют синтетический звук и тестовые имитации провайдеров. Работу в реальной организации Genesys, доступ у провайдеров и развёрнутый контейнер проверяют отдельно. Публичное распространение зависит от подтверждения происхождения кода и выбора лицензии владельцем.
