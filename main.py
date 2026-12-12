"""
Plugin Poster — бот-оформитель постов для канала с плагинами.

Новый плагин:  файл → категория → публикация
Обновление:    файл с новой версией → что нового → публикация

Всё остальное бот берёт из метаданных файла сам: название, версию,
описание, автора, минимальную версию клиента, наличие настроек и команды.

Запуск:
    pip install -r requirements.txt
    cp .env.example .env  &&  заполнить
    python main.py
"""

import ast
import asyncio
import html
import io
import json
import logging
import os
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional

from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError, TelegramRetryAfter
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from dotenv import load_dotenv

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN", "")
CHANNEL_ID = os.getenv("CHANNEL_ID", "@lasryPlugins")
CHANNEL_LINK = os.getenv("CHANNEL_LINK", "@lasryPlugins")
CATALOG_PATH = os.getenv("CATALOG_PATH", "published.json")
ADMIN_IDS = {int(x) for x in os.getenv("ADMIN_IDS", "").replace(" ", "").split(",") if x}

MAX_FILE_BYTES = 512 * 1024
CAPTION_LIMIT = 1024

CATEGORIES = {
    "utils": "Утилиты",
    "custom": "Кастомизация",
    "privacy": "Приватность",
    "media": "Медиа",
    "other": "Разное",
}
CATEGORY_EMOJI = {"utils": "🛠", "custom": "🎨", "privacy": "🔒", "media": "🖼", "other": "🧩"}

META_KEYS = (
    "__id__", "__name__", "__description__", "__author__",
    "__version__", "__app_version__", "__min_version__",
)
COMMAND_RE = re.compile(r"[\"'](\.[a-zA-Z][a-zA-Z0-9_]{1,20})[\"']")

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("plugin_poster")

catalog_lock = asyncio.Lock()
dp = Dispatcher()


TXT = {
    "start": (
        "Кидай <b>.plugin</b> — соберу пост.\n\n"
        "Если плагин уже публиковался, оформлю как обновление.\n"
        "<b>/list</b> — что выложено"
    ),
    "not_admin": "Этот бот только для админов канала.",
    "wrong_file": "Нужен файл <b>.plugin</b> или <b>.py</b>.",
    "too_big": "Файл слишком большой — похоже, это не плагин.",
    "parse_failed": "Не смог разобрать файл: {error}",
    "no_meta": "В файле нет <code>__name__</code> — это точно плагин?",
    "ask_category": "Категория?",
    "ask_changelog": "Что нового в <b>v{version}</b>?",
    "same_version": "⚠️ Версия <b>v{version}</b> уже публиковалась {date}.",
    "update_detected": "🔄 Обновление: <s>v{old}</s> → <b>v{new}</b>",
    "published": "Опубликовано в {channel}",
    "publish_failed": "Не отправилось: {error}",
    "cancelled": "Отменил.",
    "nothing_to_cancel": "Нечего отменять.",
    "expired": "Черновик потерялся. Кинь файл заново.",
    "empty_catalog": "Пока ничего не опубликовано.",
}


class PostStates(StatesGroup):
    category = State()
    changelog = State()
    confirm = State()


@dataclass
class PluginDraft:
    file_id: str
    file_name: str
    plugin_id: str = ""
    meta: Dict[str, Any] = field(default_factory=dict)
    has_settings: bool = False
    commands: List[str] = field(default_factory=list)
    category: str = ""
    is_update: bool = False
    prev_version: str = ""
    changelog: str = ""


# -------------------------------------------------------------------- каталог

async def load_catalog() -> Dict[str, Dict[str, Any]]:
    async with catalog_lock:
        if not os.path.exists(CATALOG_PATH):
            return {}
        try:
            with open(CATALOG_PATH, "r", encoding="utf-8") as handle:
                data = json.load(handle)
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError) as e:
            logger.error("каталог не читается: %s", e)
            return {}


async def save_entry(plugin_id: str, entry: Dict[str, Any]):
    async with catalog_lock:
        data: Dict[str, Any] = {}
        if os.path.exists(CATALOG_PATH):
            try:
                with open(CATALOG_PATH, "r", encoding="utf-8") as handle:
                    loaded = json.load(handle)
                    data = loaded if isinstance(loaded, dict) else {}
            except (OSError, ValueError) as e:
                logger.error("каталог повреждён, начинаю новый: %s", e)
        data[plugin_id] = entry
        temp_path = CATALOG_PATH + ".tmp"
        with open(temp_path, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
        os.replace(temp_path, CATALOG_PATH)  # атомарно, файл не рвётся на полпути


# -------------------------------------------------------------------- разбор

def parse_plugin_source(source: str) -> Dict[str, Any]:
    """Метаданные через AST — файл не исполняется."""
    tree = ast.parse(source)
    meta: Dict[str, Any] = {}
    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        for target in node.targets:
            if isinstance(target, ast.Name) and target.id in META_KEYS:
                try:
                    meta[target.id] = ast.literal_eval(node.value)
                except (ValueError, SyntaxError):
                    continue
    return meta


def detect_commands(source: str) -> List[str]:
    found: List[str] = []
    for match in COMMAND_RE.findall(source):
        if match not in found:
            found.append(match)
    return found[:5]


# ---------------------------------------------------------------------- пост

def build_post(draft: PluginDraft) -> str:
    meta = draft.meta
    name = html.escape(str(meta.get("__name__", draft.file_name)))
    version = html.escape(str(meta.get("__version__", "1.0")))
    description = html.escape(str(meta.get("__description__", "")).strip())
    author = html.escape(str(meta.get("__author__", CHANNEL_LINK)))
    min_version = meta.get("__app_version__") or meta.get("__min_version__") or ""
    min_version = html.escape(str(min_version).lstrip(">=").strip())

    emoji = CATEGORY_EMOJI.get(draft.category, "🧩")
    category = CATEGORIES.get(draft.category, "Разное")

    if draft.is_update and draft.prev_version:
        head = f"🔄  <b>{name}</b>   <s>v{html.escape(draft.prev_version)}</s> → <b>v{version}</b>"
    else:
        head = f"{emoji}  <b>{name}</b>   <code>v{version}</code>"
    lines = [head, ""]

    if draft.is_update and draft.changelog:
        changelog = html.escape(draft.changelog)
        tag = "<blockquote expandable>" if len(changelog) > 220 else "<blockquote>"
        lines.append(f"{tag}<b>Что нового</b>\n<i>{changelog}</i></blockquote>")
        lines.append("")
    elif description:
        tag = "<blockquote expandable>" if len(description) > 220 else "<blockquote>"
        lines.append(f"{tag}<i>{description}</i></blockquote>")
        lines.append("")

    if draft.commands:
        lines.append("   ".join(f"<code>{html.escape(c)}</code>" for c in draft.commands))
    lines.append(f"<i>Настройки:</i>  <b>{'есть' if draft.has_settings else 'нет'}</b>")
    if min_version:
        lines.append(f"<i>Клиент:</i>  <b>{min_version}+</b>")
    lines.append(f"<i>Автор:</i>  <b>{author}</b>")
    lines.append("")
    lines.append("<i>Файл выше → «Установить» → «Включить после установки»</i>")
    lines.append("")
    lines.append(f"#{category} #exteraGram #AyuGram")

    post = "\n".join(lines)
    if len(post) > CAPTION_LIMIT:
        body = draft.changelog if (draft.is_update and draft.changelog) else description
        escaped = html.escape(body) if body else ""
        if escaped:
            overflow = len(post) - CAPTION_LIMIT + 3
            trimmed = escaped[: max(0, len(escaped) - overflow)].rstrip() + "…"
            post = post.replace(f"<i>{escaped}</i>", f"<i>{trimmed}</i>")
        else:
            post = post[:CAPTION_LIMIT]
    return post


def post_kb() -> InlineKeyboardMarkup:
    handle = CHANNEL_LINK.lstrip("@")
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="🧩 Все плагины", url=f"https://t.me/{handle}")]]
    )


def post_link(message_id: Optional[int]) -> str:
    if not message_id or not CHANNEL_ID.startswith("@"):
        return ""
    return f"https://t.me/{CHANNEL_ID.lstrip('@')}/{message_id}"


async def safe_call(coro, chat_id: Any = None):
    try:
        return await coro
    except TelegramRetryAfter as e:
        logger.warning("flood wait %s с", e.retry_after)
        await asyncio.sleep(e.retry_after + 1)
        return await coro
    except TelegramForbiddenError:
        logger.error("нет доступа к %s — бот не админ канала?", chat_id)
        raise
    except TelegramBadRequest as e:
        logger.error("bad request для %s: %s", chat_id, e)
        raise


# ------------------------------------------------------------------ клавиатуры

def is_admin(user_id: int) -> bool:
    return not ADMIN_IDS or user_id in ADMIN_IDS


def category_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=f"{CATEGORY_EMOJI[key]} {title}", callback_data=f"cat:{key}")]
            for key, title in CATEGORIES.items()
        ]
    )


def skip_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="⏭ Без списка изменений", callback_data="log:skip")]]
    )


def confirm_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="✅ Опубликовать", callback_data="pub:go")],
            [
                InlineKeyboardButton(text="✏️ Категория", callback_data="pub:redo"),
                InlineKeyboardButton(text="❌ Отмена", callback_data="pub:cancel"),
            ],
        ]
    )


async def load_draft(state: FSMContext) -> Optional[PluginDraft]:
    raw = (await state.get_data()).get("draft")
    return PluginDraft(**raw) if raw else None


async def save_draft(state: FSMContext, draft: PluginDraft):
    await state.update_data(draft=asdict(draft))


async def show_preview(message: Message, bot: Bot, state: FSMContext, draft: PluginDraft):
    await state.set_state(PostStates.confirm)
    post = build_post(draft)
    await bot.send_document(message.chat.id, draft.file_id, caption=post, reply_markup=post_kb())
    await message.answer("Публикуем?", reply_markup=confirm_kb())


# ------------------------------------------------------------------ хендлеры

@dp.message(CommandStart())
async def on_start(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        await message.answer(TXT["not_admin"])
        return
    await state.clear()
    await message.answer(TXT["start"])


@dp.message(Command("cancel"))
async def on_cancel(message: Message, state: FSMContext):
    if await state.get_state() is None:
        await message.answer(TXT["nothing_to_cancel"])
        return
    await state.clear()
    await message.answer(TXT["cancelled"])


@dp.message(Command("list"))
async def on_list(message: Message):
    if not is_admin(message.from_user.id):
        await message.answer(TXT["not_admin"])
        return

    catalog = await load_catalog()
    if not catalog:
        await message.answer(TXT["empty_catalog"])
        return

    entries = sorted(catalog.items(), key=lambda kv: kv[1].get("updated_at", ""), reverse=True)
    lines = [f"🧩 <b>Опубликовано: {len(entries)}</b>", ""]
    for plugin_id, entry in entries:
        name = html.escape(str(entry.get("name", plugin_id)))
        version = html.escape(str(entry.get("version", "?")))
        category = CATEGORIES.get(entry.get("category", ""), "")
        updated = str(entry.get("updated_at", ""))[:10]
        link = post_link(entry.get("message_id"))
        title = f'<a href="{link}">{name}</a>' if link else f"<b>{name}</b>"
        lines.append(f"• {title} — <code>v{version}</code> · <i>{category}</i> · {updated}")
    await message.answer("\n".join(lines), disable_web_page_preview=True)


@dp.message(F.document)
async def on_document(message: Message, state: FSMContext, bot: Bot):
    if not is_admin(message.from_user.id):
        await message.answer(TXT["not_admin"])
        return

    document = message.document
    file_name = document.file_name or "plugin"
    if not file_name.endswith((".plugin", ".py")):
        await message.answer(TXT["wrong_file"])
        return
    if (document.file_size or 0) > MAX_FILE_BYTES:
        await message.answer(TXT["too_big"])
        return

    buffer: io.BytesIO = await bot.download(document.file_id)
    source = buffer.read().decode("utf-8", errors="replace")

    try:
        meta = parse_plugin_source(source)
    except SyntaxError as e:
        await message.answer(TXT["parse_failed"].format(error=html.escape(str(e))))
        return

    if "__name__" not in meta:
        await message.answer(TXT["no_meta"])
        return

    plugin_id = str(meta.get("__id__", "") or file_name.rsplit(".", 1)[0])
    version = str(meta.get("__version__", "1.0"))
    draft = PluginDraft(
        file_id=document.file_id,
        file_name=file_name,
        plugin_id=plugin_id,
        meta=meta,
        has_settings="def create_settings" in source,
        commands=detect_commands(source),
    )

    catalog = await load_catalog()
    known = catalog.get(plugin_id)

    if known:
        draft.is_update = True
        draft.prev_version = str(known.get("version", ""))
        draft.category = str(known.get("category", "other"))
        await save_draft(state, draft)

        if draft.prev_version == version:
            await message.answer(
                TXT["same_version"].format(
                    version=html.escape(version), date=str(known.get("updated_at", ""))[:10]
                )
            )
        else:
            await message.answer(
                TXT["update_detected"].format(
                    old=html.escape(draft.prev_version), new=html.escape(version)
                )
            )
        await state.set_state(PostStates.changelog)
        await message.answer(
            TXT["ask_changelog"].format(version=html.escape(version)), reply_markup=skip_kb()
        )
        return

    await save_draft(state, draft)
    await state.set_state(PostStates.category)
    await message.answer(TXT["ask_category"], reply_markup=category_kb())


@dp.callback_query(PostStates.category, F.data.startswith("cat:"))
async def on_category(call: CallbackQuery, state: FSMContext, bot: Bot):
    draft = await load_draft(state)
    if draft is None:
        await call.message.answer(TXT["expired"])
        await state.clear()
        await call.answer()
        return

    draft.category = call.data.split(":", 1)[1]
    await save_draft(state, draft)
    await call.message.edit_text(f"Категория: <b>{CATEGORIES[draft.category]}</b>")
    await show_preview(call.message, bot, state, draft)
    await call.answer()


@dp.message(PostStates.changelog, F.text)
async def on_changelog(message: Message, state: FSMContext, bot: Bot):
    draft = await load_draft(state)
    if draft is None:
        await message.answer(TXT["expired"])
        await state.clear()
        return
    draft.changelog = message.text.strip()[:600]
    await save_draft(state, draft)
    await show_preview(message, bot, state, draft)


@dp.callback_query(PostStates.changelog, F.data == "log:skip")
async def on_changelog_skip(call: CallbackQuery, state: FSMContext, bot: Bot):
    draft = await load_draft(state)
    if draft is None:
        await call.message.answer(TXT["expired"])
        await state.clear()
        await call.answer()
        return
    await call.message.edit_text("Без списка изменений")
    await show_preview(call.message, bot, state, draft)
    await call.answer()


@dp.callback_query(PostStates.confirm, F.data.startswith("pub:"))
async def on_confirm(call: CallbackQuery, state: FSMContext, bot: Bot):
    action = call.data.split(":", 1)[1]

    if action == "cancel":
        await state.clear()
        await call.message.edit_text(TXT["cancelled"])
        await call.answer()
        return

    draft = await load_draft(state)
    if draft is None:
        await call.message.answer(TXT["expired"])
        await state.clear()
        await call.answer()
        return

    if action == "redo":
        await state.set_state(PostStates.category)
        await call.message.edit_text(TXT["ask_category"], reply_markup=category_kb())
        await call.answer()
        return

    post = build_post(draft)
    try:
        sent = await safe_call(
            bot.send_document(CHANNEL_ID, draft.file_id, caption=post, reply_markup=post_kb()),
            CHANNEL_ID,
        )
    except Exception as e:
        logger.exception("публикация не удалась")
        await call.message.answer(TXT["publish_failed"].format(error=html.escape(str(e))))
        await call.answer()
        return

    await save_entry(
        draft.plugin_id,
        {
            "name": str(draft.meta.get("__name__", draft.plugin_id)),
            "version": str(draft.meta.get("__version__", "1.0")),
            "category": draft.category,
            "message_id": getattr(sent, "message_id", None),
            "updated_at": datetime.now().isoformat(timespec="seconds"),
        },
    )

    await state.clear()
    await call.message.edit_text(TXT["published"].format(channel=html.escape(CHANNEL_LINK)))
    await call.answer("Готово")


async def main():
    if not BOT_TOKEN:
        raise SystemExit("BOT_TOKEN не задан — заполни .env")

    bot = Bot(BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    me = await bot.get_me()
    catalog = await load_catalog()
    logger.info("запуск @%s, канал %s, в каталоге %s", me.username, CHANNEL_ID, len(catalog))
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
