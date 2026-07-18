import asyncio
import json
import os
import subprocess
import textwrap
from pathlib import Path
from urllib.parse import quote

import aiohttp
from aiogram import Bot, Dispatcher, Router, F
from aiogram.filters import Command
from aiogram.types import Message
from openai import AsyncOpenAI

DATA_DIR = Path(os.getenv("AGENT_WORKDIR", "./agent_workspace")).resolve()
DATA_DIR.mkdir(parents=True, exist_ok=True)
CONFIG_FILE = DATA_DIR / ".agent_config.json"
MAX_OUTPUT = 12000
router = Router()


def load_config():
    default = {
        "api_base": os.getenv("OPENAI_BASE_URL", "https://api.zyloo.io/v1"),
        "api_key": os.getenv("OPENAI_API_KEY", ""),
        "model": os.getenv("MODEL", "zyloo/kimi-k3"),
    }
    if CONFIG_FILE.exists():
        try:
            default.update(json.loads(CONFIG_FILE.read_text()))
        except Exception:
            pass
    return default


def save_config(c):
    CONFIG_FILE.write_text(json.dumps(c, ensure_ascii=False, indent=2))


def admin_only(message: Message) -> bool:
    return message.from_user is not None and message.from_user.id == int(os.environ["ADMIN_ID"])


def cfg():
    return load_config()


def client():
    c = cfg()
    if not c["api_key"]:
        raise RuntimeError("API key не задан. Используйте /key ВАШ_КЛЮЧ")
    return AsyncOpenAI(api_key=c["api_key"], base_url=c["api_base"])


SYSTEM = f"""Ты Telegram-агент. Рабочая папка: {DATA_DIR}. Отвечай по-русски, кратко и по делу.
У тебя есть инструменты: shell (выполнение команд), read_file/write_file (файлы), fetch_url/search_web (интернет).
Выбирай инструменты сам, когда это полезно. Перед опасными/разрушающими командами попроси подтверждение.
Используй только рабочую папку для файлов. Результат действий показывай пользователю."""


def tool_defs():
    return [
        {"type":"function","function":{"name":"shell","description":"Выполнить shell-команду в рабочей папке","parameters":{"type":"object","properties":{"command":{"type":"string"}},"required":["command"]}}},
        {"type":"function","function":{"name":"read_file","description":"Прочитать текстовый файл внутри рабочей папки","parameters":{"type":"object","properties":{"path":{"type":"string"}},"required":["path"]}}},
        {"type":"function","function":{"name":"write_file","description":"Создать или перезаписать текстовый файл внутри рабочей папки","parameters":{"type":"object","properties":{"path":{"type":"string"},"content":{"type":"string"}},"required":["path","content"]}}},
        {"type":"function","function":{"name":"fetch_url","description":"Загрузить веб-страницу по URL","parameters":{"type":"object","properties":{"url":{"type":"string"}},"required":["url"]}}},
        {"type":"function","function":{"name":"search_web","description":"Поиск в интернете через DuckDuckGo","parameters":{"type":"object","properties":{"query":{"type":"string"}},"required":["query"]}}},
    ]


def safe_path(p):
    # Полный доступ к файловой системе для единственного администратора.
    # Абсолютные пути используются как есть, относительные — от рабочей папки.
    x = Path(p).expanduser()
    return x.resolve() if x.is_absolute() else (DATA_DIR / x).resolve()


async def run_tool(name, args):
    if name == "shell":
        proc = await asyncio.create_subprocess_shell(args["command"], cwd=DATA_DIR, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
        try: out, _ = await asyncio.wait_for(proc.communicate(), timeout=120)
        except asyncio.TimeoutError:
            proc.kill(); return "Остановлено: timeout 120 секунд"
        return out.decode("utf-8", errors="replace")[-MAX_OUTPUT:]
    if name == "read_file":
        return safe_path(args["path"]).read_text(encoding="utf-8")[-MAX_OUTPUT:]
    if name == "write_file":
        p = safe_path(args["path"]); p.parent.mkdir(parents=True, exist_ok=True); p.write_text(args["content"], encoding="utf-8"); return f"Записано: {p.relative_to(DATA_DIR)}"
    if name == "fetch_url":
        async with aiohttp.ClientSession() as s:
            async with s.get(args["url"], timeout=30) as r: return (await r.text(errors="replace"))[:MAX_OUTPUT]
    if name == "search_web":
        url = "https://html.duckduckgo.com/html/?q=" + quote(args["query"])
        async with aiohttp.ClientSession() as s:
            async with s.get(url, headers={"User-Agent":"Mozilla/5.0"}, timeout=30) as r: return (await r.text(errors="replace"))[:MAX_OUTPUT]
    return "Неизвестный инструмент"


async def ask_agent(text):
    c = client(); messages = [{"role":"system","content":SYSTEM},{"role":"user","content":text}]
    for _ in range(8):
        res = await c.chat.completions.create(model=cfg()["model"], messages=messages, tools=tool_defs(), tool_choice="auto")
        m = res.choices[0].message; messages.append(m)
        if not m.tool_calls: return m.content or "Готово."
        for call in m.tool_calls:
            try: result = await run_tool(call.function.name, json.loads(call.function.arguments))
            except Exception as e: result = f"Ошибка: {e}"
            messages.append({"role":"tool","tool_call_id":call.id,"content":result})
    return "Слишком много шагов инструментов; остановлено."


@router.message(Command("start"))
async def start(m: Message):
    if admin_only(m): await m.answer("Агент готов. Команды: /api URL, /key KEY, /model NAME, /status\nПросто отправьте задачу.")

@router.message(Command("api"))
async def api(m: Message):
    if admin_only(m):
        a=m.text.split(maxsplit=1); c=cfg(); c["api_base"]=a[1].strip() if len(a)>1 else c["api_base"]; save_config(c); await m.answer(f"API: {c['api_base']}")

@router.message(Command("key"))
async def key(m: Message):
    if admin_only(m):
        a=m.text.split(maxsplit=1)
        if len(a)<2: return await m.answer("Использование: /key ВАШ_API_КЛЮЧ")
        c=cfg(); c["api_key"]=a[1].strip(); save_config(c); await m.answer("API key сохранён. Сообщение с ключом лучше удалить.")

@router.message(Command("model"))
async def model(m: Message):
    if admin_only(m):
        a=m.text.split(maxsplit=1); c=cfg(); c["model"]=a[1].strip() if len(a)>1 else c["model"]; save_config(c); await m.answer(f"Модель: {c['model']}")

@router.message(Command("status"))
async def status(m: Message):
    if admin_only(m):
        c=cfg(); await m.answer(f"API: {c['api_base']}\nModel: {c['model']}\nKey: {'задан' if c['api_key'] else 'не задан'}\nWorkdir: {DATA_DIR}")

@router.message(F.text)
async def chat(m: Message):
    if not admin_only(m): return
    try:
        await m.bot.send_chat_action(m.chat.id, "typing")
        answer=await ask_agent(m.text)
        await m.answer(answer[:4090])
    except Exception as e: await m.answer(f"Ошибка: {e}")

async def main():
    token=os.getenv("TELEGRAM_BOT_TOKEN")
    if not token or not os.getenv("ADMIN_ID"): raise SystemExit("Нужны TELEGRAM_BOT_TOKEN и ADMIN_ID")
    bot=Bot(token); dp=Dispatcher(); dp.include_router(router); await dp.start_polling(bot)

if __name__ == "__main__": asyncio.run(main())
