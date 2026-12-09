# Genesys Voice AI Lab

[English](README.md) · [Українська](README.uk.md) · [Русский](README.ru.md)

Независимая экспериментальная лаборатория для инженеров Genesys Cloud CX. Один Python-сервис и Docker-образ поддерживают шесть голосовых адаптеров для синтетических звонков в Sandbox. Production-квалификация относится к отдельному этапу. Первые приоритеты DEV — OpenAI Realtime и ElevenLabs Realtime.

## Возможности и архитектура

Один сервис принимает подписанные WebSocket-подключения AudioHook, обрабатывает проверку активации и двусторонний поток PCMU 8 кГц, управляет воспроизведением и возвращает результат в Architect. Architect отвечает за маршрутизацию после завершения сессии. В проекте есть адаптеры OpenAI Realtime, OpenAI GPT-Live, ElevenLabs Realtime, Google Gemini Live, xAI Grok Voice и Phonic AI. Поддержка функций и показателей использования зависит от адаптера. [Архитектура](docs/ARCHITECTURE.md)

## Запуск в LOCAL

Нужны Python 3.12, uv и PowerShell 7. Выполните команды из корня репозитория.

~~~powershell
uv sync --locked
./scripts/New-LocalFixture.ps1 -Unified
$env:PYTHONPATH = 'src'
./.venv/Scripts/python -m voice_ai_lab --config .tools/local-smoke/host.toml
~~~

Проверьте `http://127.0.0.1:8080/healthz`. Инструкции для Linux, настройка профилей, запуск Docker Compose и диагностика собраны в руководстве. [Руководство оператора](docs/ru/GUIDE.md)

## Конфигурация, DEV и безопасность

Для LOCAL сгенерируйте синтетический профиль. Для DEV скопируйте TOML с шестью профилями, добавьте только ключи выбранных провайдеров и проверьте настройки через `--check-config`. Architect переключает профиль между звонками через `AI_PROFILE`. Ключи, адреса и разрешения инструментов задаются на сервере. [LOCAL](config/unified-local.example.toml) · [DEV](config/multi-provider.example.toml) · [Compose](docs/DEPLOYMENT_PLAN.md) · [Инструкция Architect](docs/ARCHITECT_QUICKSTART.md)

## Состояние проверки

LOCAL-проверки используют синтетические звонки и тестовые транспорты. Активация Genesys, доступ к моделям, качество аудио и стоимость требуют отдельной DEV-проверки. [DEV](docs/LIVE_COMPARISON.md) · [Release](docs/RELEASE_NOTES.md)
