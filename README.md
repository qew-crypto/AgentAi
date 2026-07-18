# Telegram AI Agent

Приватный Telegram-бот для одного администратора. Поддерживает OpenAI-compatible API, инструменты shell, файлы и интернет.

## Запуск

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# заполните TELEGRAM_BOT_TOKEN и ADMIN_ID
set -a; source .env; set +a
python telegram_agent_bot.py
```

`ADMIN_ID` — числовой ID пользователя, которому разрешён доступ. Получить ID можно через @userinfobot.

## Настройка из Telegram

- `/api https://api.zyloo.io/v1`
- `/key YOUR_KEY`
- `/model zyloo/kimi-k3`
- `/status`

Ключ сохраняется в `agent_workspace/.agent_config.json`. Не публикуйте этот файл и логи.

## Важно

Бот имеет полный реальный доступ к shell и файловой системе компьютера, а также к интернету. Ограничение доступа остаётся только по `ADMIN_ID`. Любой текст от администратора может привести к выполнению команд, изменению или удалению файлов. Запускайте только на машине, которой готовы полностью доверить боту; перед использованием проверьте условия и совместимость модели/инструментов у провайдера Zyloo.
