import io
import os
import re
import html
import json
import math
import asyncio
from typing import Callable, Dict, Any, Awaitable
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from uuid import uuid4
from zipfile import BadZipFile
from aiogram.exceptions import TelegramAPIError
from salary_compare import comparison_png, read_totals, workbook
from rating import CONFIG, calculate_rating, counts, growth, money, summary
from datetime import datetime, timedelta, time as datetime_time
from zoneinfo import ZoneInfo
import matplotlib.colors as mcolors
from aiogram import Bot, Dispatcher, F, BaseMiddleware
from aiogram.types import (
    Message,
    TelegramObject,
    ReplyKeyboardMarkup,
    KeyboardButton,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
    CallbackQuery,
    BufferedInputFile,
)
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.filters import CommandStart, Command

BOT_TOKEN = os.environ.get("BOT_TOKEN", "")
GROUP_CONFIG_FILE = os.environ.get("KC_GROUP_CONFIG_FILE", "publication_group.json")
DEFAULT_TELEGRAM_GROUP_ID = -4382894214


def load_publication_group():
    try:
        with open(GROUP_CONFIG_FILE, encoding="utf-8") as file:
            group_id = int(json.load(file)["chat_id"])
        if group_id < 0:
            return group_id
    except (OSError, ValueError, KeyError, TypeError):
        pass
    try:
        group_id = int(os.environ.get("TARGET_TELEGRAM_GROUP_ID", DEFAULT_TELEGRAM_GROUP_ID))
        return group_id if group_id < 0 else DEFAULT_TELEGRAM_GROUP_ID
    except ValueError:
        return DEFAULT_TELEGRAM_GROUP_ID


TARGET_TELEGRAM_GROUP_ID = load_publication_group()


def save_publication_group(chat_id):
    global TARGET_TELEGRAM_GROUP_ID
    if chat_id >= 0:
        raise ValueError("Нужен ID группы.")
    temporary = GROUP_CONFIG_FILE + ".tmp"
    with open(temporary, "w", encoding="utf-8") as file:
        json.dump({"chat_id": chat_id}, file)
    os.replace(temporary, GROUP_CONFIG_FILE)
    TARGET_TELEGRAM_GROUP_ID = chat_id

# Список ID администраторов и целевой группы
ADMIN_IDS = [
    294001568,
    210925919,
    860289743,
    8988853912,
    1123139753,
]

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()

class AdminPrivateOnlyMiddleware(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[TelegramObject, Dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: Dict[str, Any]
    ) -> Any:
        user = data.get("event_from_user")
        chat = data.get("event_chat")

        if not chat:
            return
        if chat.type != "private":
            # Never enable reports or other private admin actions in a group.
            if (chat.type in ("group", "supergroup") and user and user.id in ADMIN_IDS
                    and isinstance(event, Message)
                    and re.fullmatch(r"/setgroup(?:@[\w]+)?(?:\s+.*)?", event.text or "", re.S)):
                return await handler(event, data)
            return

        if not user or user.id not in ADMIN_IDS:
            if isinstance(event, Message):
                await event.answer("⛔ У вас нет доступа к этому боту.")
            elif isinstance(event, CallbackQuery):
                await event.answer("⛔ У вас нет доступа к этому боту.", show_alert=True)
            return

        if isinstance(event, Message) and event.text in MENU_ACTIONS and data.get("raw_state"):
            await data["state"].clear()
            data["raw_state"] = None

        return await handler(event, data)

dp.message.outer_middleware(AdminPrivateOnlyMiddleware())
dp.callback_query.outer_middleware(AdminPrivateOnlyMiddleware())

TEMPLATES_FILE = "templates.json"

DEFAULT_TEMPLATES = {
    "1": (
        "Начинаем день активно, в темпе и с хорошим настроем! Сегодня наша задача - максимально поднять показатели и показать, на что мы способны. 😊\n\n"
        "Особое внимание уделяем конверсии и рабочему времени - держим показатели на высоте и не теряем ни одной возможности! 💻\n\n"
        "Утро - самая лучшая возможность задать хороший старт на всю смену. Помним, что до обеденного времени не берем перерывы и обеды 🏋️\n\n"
        "Вы можете, вы лучшие 🤩\n\n"
        "Реакции 🌹"
    ),
    "2": (
        "Ребята, нужно поднажать, как мы умеем! Каждый дозвоненный клиент - наше золото, и наша задача забрать из него максимум: сохранить качество разговора и довести до успешного результата 📞\n\n"
        "Зеленой зоны много - вы лучшие. Уже показываете, как нужно работать и держать результат ❤️\n\n"
        "А те, кто пока ниже - я знаю, что ваше место тоже там. Отбрасываем сомнения, поднажимаем и подтягиваемся к своим коллегам 🏋️\n\n"
        "Следим за категориями, стремимся не падать ниже 1-2, чтобы не сталкиваться с долгим поиском 🙈\n\n"
        "Особое внимание сейчас на конверсию, пока проседаем, но еще есть время все исправить. Так что показываем результат лучших и забираем всё золото, которое есть 🤩\n\n"
        "Не переживаем из-за поиска и таймера, мы видим технические проблемы и фиксики стараются максимально оперативно их подсвечивать и решать 😊\n\n"
        "Дайте реакцию 🏳️"
    ),
    "3": (
        "Звонков в обеденное время не так много, так что сейчас наша ключевая задача работать на качество каждого звонка и повышать конверсию, а так же следить за рабочим временем 👍\n\n"
        "Поэтому сохраняем и удерживаем каждого клиента - дабы забрать все, что можем - золото и его душу 📞\n\n"
        "Зеленой зоны много - Лучшие ❤️\n\n"
        "Ребята которые ниже - знаю, что ваше место там же - пора поднажать и подходить к коллегам ❤️‍🩹\n\n"
        "Дайте реакцию 😆"
    ),
    "4": (
        "Ребята, собираемся и усиливаем показатели! 🏋️\n\n"
        "Особенно делаем упор на продуктивное рабочее время и продолжаем держать конверсию. Наращиваем темп и забираем максимум из каждого звонка! 🚗\n\n"
        "Вечером особенно важно не просесть - держим темп до самого конца. Старайтесь максимально дольше оставаться в линии и использовать рабочее время эффективно 💻\n\n"
        "Показываем, на что способны! 🤩\n\n"
        "Реакции 🌹"
    ),
    "5": (
        "Последний рывок вверх, дорабатываем часы и поднимаем конверсию"
    ),
    "6": (
        "Результаты за сегодня"
    ),
}

def load_templates():
    if os.path.exists(TEMPLATES_FILE):
        try:
            with open(TEMPLATES_FILE, "r", encoding="utf-8-sig") as f:
                data = json.load(f)
                return {**DEFAULT_TEMPLATES, **data}
        except Exception:
            pass
    return DEFAULT_TEMPLATES.copy()

def save_templates(templates):
    with open(TEMPLATES_FILE, "w", encoding="utf-8") as f:
        json.dump(templates, f, ensure_ascii=False, indent=2)

MENU_SECTIONS = {
    "📊 Срезы и отчёты": [
        ["Срез для группы", "Срез для админки"], ["Срез для наставников", "Заход %"],
        ["Отчет в группу неделя", "Результаты за месяц"],
        ["Отчет за кластер", "Собрать дневной отчет"],
    ],
    "👥 Операторы и рейтинг": [["Анализ операторов", "Рейтинг 8 кластер"], ["Фокусировка"]],
    "📈 Сравнения": [["Сравнительный по ГП", "Сравнительный по ГП неделя"], ["Сравнить ЗП 1 и 2.0"]],
    "⚙️ Настройки": [["Загрузить базу тегов", "⚙️ Редактировать шаблоны"]],
}
BACK_TO_MENU = "⬅️ Главное меню"
MENU_ACTIONS = {label for rows in MENU_SECTIONS.values() for row in rows for label in row}


def menu_keyboard(rows):
    return ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text=label) for label in row] for row in rows],
                               resize_keyboard=True)


sections = list(MENU_SECTIONS)
main_kb = menu_keyboard([sections[:2], sections[2:]])


class ReportFSM(StatesGroup):
    compare_first = State()
    compare_second = State()
    compare_project = State()
    waiting_for_file = State()
    waiting_for_caption = State()
    waiting_for_group_number = State()
    waiting_for_staff_numbers = State()
    waiting_for_gp_average = State()
    waiting_for_tags_file = State()
    waiting_for_template_text = State()
    waiting_for_mentor_mappings = State()
    waiting_for_mentor_file_before = State()
    waiting_for_mentor_file_after = State()
    waiting_for_zakhod_file = State()
    waiting_for_zakhod_group = State()

    waiting_for_rating_file = State()
    waiting_for_staff_plan = State()
    waiting_for_operator = State()
    waiting_for_cp = State()
    waiting_for_cp_file = State()

    waiting_for_focus_file = State()
    waiting_for_cluster_file = State()
    waiting_for_cluster_staff = State()
    daily_entries_file = State()
    daily_entries_groups = State()
    daily_salary_file = State()
    daily_comp_groups = State()
    daily_rank_file = State()
    daily_previous_file = State()

user_sessions = {}
recent_files = {}

cached_group_posts = {}
cached_text_posts = {}

def percent_value(value):
    if pd.isna(value):
        return float("nan")
    if isinstance(value, str) and "%" in value:
        return clean_num_val(value, float("nan"))
    return clean_num_val(value, float("nan")) * 100


def group_numbers(df):
    return df["Ответственный"].astype(str).str.extract(r"^\s*(\d+)\s+группа\b", flags=re.I, expand=False)


def select_group(df, number):
    return df.loc[group_numbers(df).eq(str(number))].copy()


def prepare_salary(df):
    df = df.copy()
    df.columns = df.columns.astype(str).str.strip()
    required = {"ФИО", "Ответственный", "Смен", "Рабочее время", "Время перерывов", "Всего", "Успешные", "Недозвон", "Некоректные", "% успешных по дозвону", "% дозвона до человека", "% у рабочего места"}
    # Accept both spellings of the export column.
    if "Некорректные" in df and "Некоректные" not in df:
        df = df.rename(columns={"Некорректные": "Некоректные"})
    missing = required - set(df.columns)
    if missing:
        raise ValueError("Не хватает столбцов: " + ", ".join(sorted(missing)))
    df = df[df["ФИО"].notna() & ~df["ФИО"].astype(str).str.match(r"^\s*(итого|среднее|всего)\b", case=False)]
    if "ID" in df and df["ID"].dropna().duplicated().any():
        raise ValueError("В выгрузке повторяются ID операторов")
    return df.copy()


def count_human_contacts(df):
    calls = df["Всего"].map(clean_num_val)
    contact_rate = df["% дозвона до человека"].map(percent_value)
    return (calls * contact_rate / 100).round().sum()


def group_averages(df, weekly):
    denominator = df["Смен"].sum() if weekly else len(df)
    if denominator <= 0:
        raise ValueError("Нет операторов или смен для расчёта")
    result = {}
    for c in ("Рабочее время", "Время перерывов"):
        result[c] = format_seconds_global(df[c].apply(parse_time_seconds_global).sum() / denominator)
    for c in ("Всего", "Успешные", "ЗП"):
        if c in df:
            result[c] = df[c].apply(clean_num_val).sum() / denominator
    return result

def clean_fio_string(text: str) -> str:
    if not text or pd.isnull(text):
        return ""
    s = str(text)
    s = re.sub(r"\(.*?\)", "", s)
    s = re.sub(r"\b(У|ОБ|НС|СВ)\b", "", s, flags=re.IGNORECASE)
    s = re.sub(r"[^а-яА-ЯёЁa-zA-Z\s]", " ", s)
    return " ".join(s.split()).strip()

def get_tags_map() -> dict:
    if os.path.exists("tags.json"):
        try:
            with open("tags.json", "r", encoding="utf-8-sig") as f:
                return json.load(f)
        except Exception:
            pass
    return {}

def get_tag_for_fio(fio_raw: str, tags_dict: dict) -> str:
    cleaned = clean_fio_string(fio_raw)
    if not cleaned:
        return ""

    tokens = cleaned.lower().split()
    cleaned_lower = cleaned.lower()

    for db_fio, tag in tags_dict.items():
        if clean_fio_string(db_fio).lower() == cleaned_lower:
            return tag.strip() if tag and str(tag).lower() != "nan" else cleaned

    if len(tokens) >= 2:
        matches = [str(tag).strip() for name, tag in tags_dict.items()
                   if clean_fio_string(name).lower().split()[:2] == tokens[:2]
                   and tag and str(tag).lower() != "nan"]
        if len(matches) == 1:
            return matches[0]

    return " ".join(cleaned.split()[:2])

def split_text(text: str, limit: int = 4000):
    parts = []
    while len(text) > limit:
        split_idx = text.rfind("\n\n", 0, limit)
        if split_idx == -1:
            split_idx = text.rfind("\n", 0, limit)
        if split_idx == -1:
            split_idx = limit
        parts.append(text[:split_idx])
        text = text[split_idx:].strip()
    if text:
        parts.append(text)
    return parts

def get_edit_templates_keyboard():
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="✏️ Сообщение 1", callback_data="tmpl_edit:1"), InlineKeyboardButton(text="✏️ Сообщение 2", callback_data="tmpl_edit:2")],
            [InlineKeyboardButton(text="✏️ Сообщение 3", callback_data="tmpl_edit:3"), InlineKeyboardButton(text="✏️ Сообщение 4", callback_data="tmpl_edit:4")],
            [InlineKeyboardButton(text="✏️ Сообщение 5", callback_data="tmpl_edit:5"), InlineKeyboardButton(text="✏️ Сообщение 6", callback_data="tmpl_edit:6")],
        ]
    )




def report_caption_parts(text, parse_mode=None):
    """Telegram captions have a 1024-character limit; never lose overflow."""
    def size(value):
        return len(value.encode("utf-16-le")) // 2

    plain = (html.unescape(re.sub(r"</?(?:b|strong|i|em|u|s|code|pre|a)(?:\s[^>]*)?>", "", text, flags=re.I))
             if parse_mode == "HTML" else text)
    if size(plain) <= 1024:
        return text, parse_mode, []
    # Long reports use plain text so that no HTML tag is cut between messages.
    remaining = plain.strip()
    parts = []
    limit = 1024
    while remaining:
        if size(remaining) <= limit:
            parts.append(remaining)
            break
        end = 0
        used = 0
        for ch in remaining:
            units = size(ch)
            if used + units > limit:
                break
            used += units
            end += 1
        cut = remaining.rfind("\n\n", 0, end + 1)
        if cut < max(1, end // 2):
            cut = remaining.rfind("\n", 0, end + 1)
        if cut < max(1, end // 2):
            cut = remaining.rfind(" ", 0, end + 1)
        if cut < 1:
            cut = end
        parts.append(remaining[:cut].rstrip())
        remaining = remaining[cut:].lstrip()
        limit = 4000
    return parts[0], None, parts[1:]


async def answer_report_card(message, image, text, *, filename="report.png", parse_mode=None, reply_markup=None):
    # Keep the original table unchanged. Text is a native Telegram caption,
    # selectable and copied/forwarded together with the photo.
    from PIL import Image
    from aiogram.exceptions import TelegramBadRequest
    caption, mode, overflow = report_caption_parts(text, parse_mode)
    with Image.open(io.BytesIO(image)) as picture:
        w, h = picture.size
        extension = ".jpg" if picture.format == "JPEG" else ".png" if picture.format == "PNG" else ""
    name = filename.rsplit(".", 1)[0] + extension if extension else filename
    kwargs = {"caption": caption, "parse_mode": mode, "reply_markup": reply_markup}
    result = None
    if w + h <= 10000 and max(w, h) <= 20 * min(w, h) and len(image) <= 10_000_000:
        try:
            result = await message.answer_photo(BufferedInputFile(image, filename=name), **kwargs)
        except TelegramBadRequest:
            pass
    if result is None:
        result = await message.answer_document(BufferedInputFile(image, filename=name), **kwargs)
    for part in overflow:
        await message.answer(part, parse_mode=None)
    return result


async def check_publication_group(chat_id):
    chat = await bot.get_chat(chat_id)
    if chat.type not in ("group", "supergroup"):
        raise ValueError("Это не группа Telegram.")
    me = await bot.get_me()
    member = await bot.get_chat_member(chat_id, me.id)
    if member.status in ("left", "kicked") or (member.status == "restricted" and not member.is_member):
        raise ValueError("Бот не состоит в группе.")
    permissions = member if member.status == "restricted" else getattr(chat, "permissions", None)
    if member.status not in ("administrator", "creator") and permissions is not None:
        if getattr(permissions, "can_send_messages", None) is False:
            raise ValueError("Боту запрещено отправлять сообщения. Разрешите отправку сообщений.")
        if getattr(permissions, "can_send_photos", None) is False:
            raise ValueError("Боту запрещено отправлять фото. Разрешите отправку медиа.")
    return chat, member


@dp.message(Command("setgroup"))
async def configure_publication_group(message: Message):
    if message.chat.type not in ("group", "supergroup"):
        me = await bot.get_me()
        await message.answer(f"Добавьте бота в нужную рабочую группу 47 и отправьте /setgroup@{me.username} прямо там, со своего аккаунта администратора бота.")
        return
    try:
        chat, member = await check_publication_group(message.chat.id)
        save_publication_group(chat.id)
    except (ValueError, TelegramAPIError, OSError) as exc:
        await message.answer(f"Не удалось привязать чат: {exc}")
        return
    await message.answer("✅ Чат публикации отчётов 47-й группы настроен.")


@dp.message(Command("groupcheck"))
async def publication_group_check(message: Message):
    try:
        chat, member = await check_publication_group(TARGET_TELEGRAM_GROUP_ID)
        await message.answer(f"✅ Чат найден: {chat.title or 'Группа'}\nID: {chat.id}\nСтатус бота: {member.status}\nПо доступным правам отправка разрешена.")
    except (ValueError, TelegramAPIError) as exc:
        await message.answer(f"❌ Чат {TARGET_TELEGRAM_GROUP_ID}: {exc}\n\n"
                             "Добавьте бота в нужную группу 47, разрешите отправку сообщений и фото, "
                             "затем откройте /setgroup в личном чате с ботом — он покажет точную команду для группы.")


def publication_error(exc):
    return (f"❌ Ошибка отправки в группу:\n<code>{html.escape(str(exc))}</code>\n\n"
            f"Текущий ID: {TARGET_TELEGRAM_GROUP_ID}.\n"
            "Проверьте доступ командой /groupcheck в личном чате с ботом. "
            "Если чат изменился, добавьте бота в нужную группу 47 и откройте /setgroup в личном чате с ботом. "
            "Затем повторите отправку.")


@dp.message(F.text.in_(set(MENU_SECTIONS)))
async def open_menu_section(message: Message, state: FSMContext):
    await state.clear()
    rows = MENU_SECTIONS[message.text] + [[BACK_TO_MENU]]
    await message.answer(message.text, reply_markup=menu_keyboard(rows))


@dp.message(F.text == BACK_TO_MENU)
@dp.message(CommandStart())
@dp.message(Command("cancel"))
async def start_cmd(message: Message, state: FSMContext):
    await state.clear()
    user_sessions.pop(message.from_user.id, None)
    await message.answer("Выберите действие или тип отчета:", reply_markup=main_kb)

@dp.message(F.text == "Сравнить ЗП 1 и 2.0")
async def start_salary_compare(message: Message, state: FSMContext):
    await state.clear()
    await state.set_state(ReportFSM.compare_first)
    await message.answer("Шаг 1 из 2. Отправьте обычную выгрузку «Зарплаты» в формате .xlsx.")


@dp.message(ReportFSM.compare_first, F.document)
@dp.message(ReportFSM.compare_second, F.document)
async def upload_salary_compare(message: Message, state: FSMContext):
    first_step = await state.get_state() == ReportFSM.compare_first.state
    name = message.document.file_name or ""
    if not name.lower().endswith(".xlsx"):
        await message.answer("Нужен файл .xlsx. Отправьте его ещё раз.")
        return
    version = re.match(r"Зарплаты\s+(2[.,]0|за период)", name, re.I)
    if version and first_step == version[1].startswith("2"):
        await message.answer("Сейчас нужна обычная выгрузка." if first_step else "Сейчас нужна выгрузка 2.0.")
        return
    period = salary_period(name)
    data = await state.get_data()
    if not first_step:
        if message.document.file_unique_id == data["compare_id"]:
            await message.answer("Это тот же файл. Отправьте выгрузку 2.0.")
            return
        if data["compare_period"] and period and data["compare_period"] != period:
            await message.answer("Периоды в названиях файлов различаются. Пришлите 2.0 за тот же период.")
            return
    try:
        stream = await bot.download(message.document)
        totals = await asyncio.to_thread(read_totals, stream)
        if first_step:
            await state.update_data(compare_totals=totals, compare_period=period,
                                    compare_id=message.document.file_unique_id)
            await state.set_state(ReportFSM.compare_second)
            await message.answer("Шаг 2 из 2. Отправьте «Зарплаты 2.0» за тот же период.")
            return
        dates = period or data["compare_period"]
        label = " — ".join(dict.fromkeys(dates)) if dates else "Сравнение выгрузок"
        projects = sorted({p for p, _ in data["compare_totals"].keys() | totals.keys()})
        request_id = uuid4().hex[:12]
        await state.update_data(compare_second_totals=totals, compare_projects=projects,
                                compare_label=label, compare_request=request_id)
        await state.set_state(ReportFSM.compare_project)
    except (ValueError, KeyError, TypeError, BadZipFile, OSError) as exc:
        await message.answer(f"Не удалось прочитать выгрузку: {html.escape(str(exc))}. Пришлите файл повторно.")
        return
    buttons = [[InlineKeyboardButton(text=project, callback_data=f"salary_project:{request_id}:{i}")]
               for i, project in enumerate(projects)]
    await message.answer("Выберите направление прозвона для сравнения.",
                         reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))


@dp.callback_query(ReportFSM.compare_project, F.data.startswith("salary_project:"))
async def select_salary_project(call: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    _, request_id, index = call.data.split(":")
    if request_id != data["compare_request"] or not index.isdigit() or int(index) >= len(data["compare_projects"]):
        await call.answer("Выберите направление в последнем меню.", show_alert=True)
        return
    await call.answer()
    project = data["compare_projects"][int(index)]
    first, second = ({k: v for k, v in data[key].items() if k[0] == project}
                     for key in ("compare_totals", "compare_second_totals"))
    label = data["compare_label"]
    report = await asyncio.to_thread(workbook, first, second, label)
    filename = re.sub(r"[^\w .–—-]", "_", project)[:80]
    try:
        picture = await asyncio.to_thread(comparison_png, first, second, project, label)
        await call.message.answer_photo(BufferedInputFile(picture, filename=f"{filename}.png"))
    except TelegramAPIError:
        await call.message.answer("Telegram не принял картинку. Отправляю диаграммы в Excel.")
    await call.message.answer_document(BufferedInputFile(report, filename=f"{filename} {label}.xlsx"),
                                       caption=f"{html.escape(project)} · Места по ЗП 2.0")


@dp.message(F.text.in_([
    "Срез для группы",
    "Срез для админки",
    "Сравнительный по ГП",
    "Отчет в группу неделя",
    "Сравнительный по ГП неделя",
    "Анализ группы", "Анализ операторов"
]))
async def choose_report_type(message: Message, state: FSMContext):
    user_sessions[message.from_user.id] = {"type": "Анализ группы" if message.text == "Анализ операторов" else message.text}
    await state.clear()
    await state.set_state(ReportFSM.waiting_for_file)
    key = (message.from_user.id, "неделя" in message.text)
    cached = recent_files.get(key)
    markup = None
    if cached:
        markup = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="Использовать последний файл", callback_data="reuse_salary")]])
    info = f"\nПоследний файл: {cached[1]}" if cached else ""
    await message.answer(f"Отправьте Excel-файл для отчета «{message.text}»:{info}", reply_markup=markup)


# ==================== ВЕТКА «ЗАХОД %» ====================
@dp.message(F.text == "Заход %")
async def start_zakhod_flow(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("Отправьте Excel-файл со статистикой заходов:")
    await state.set_state(ReportFSM.waiting_for_zakhod_file)

@dp.message(ReportFSM.waiting_for_zakhod_file, F.document)
async def handle_zakhod_file(message: Message, state: FSMContext):
    try:
        file = await bot.get_file(message.document.file_id)
        downloaded = await bot.download_file(file.file_path)
        df = pd.read_excel(io.BytesIO(downloaded.read()))

        user_sessions[message.from_user.id] = {"zakhod_df": df}
        await message.answer("Введите номер вашей группы для акцента и разбора (например: 17):")
        await state.set_state(ReportFSM.waiting_for_zakhod_group)
    except Exception as e:
        await message.answer(f"❌ Ошибка при чтении Excel-файла: {e}")
        await state.clear()

@dp.message(ReportFSM.waiting_for_zakhod_group)
async def handle_zakhod_group(message: Message, state: FSMContext):
    target_group = (message.text or "").strip()
    session = user_sessions.get(message.from_user.id, {})
    df = session.get("zakhod_df")

    if df is None:
        await message.answer("⚠️ Файл не найден. Нажмите «Заход %» заново.")
        await state.clear()
        return

    if target_group not in set(group_numbers(df).dropna()):
        await message.answer("Доступные группы: " + ", ".join(sorted(set(group_numbers(df).dropna()), key=int)))
        return
    try:
        report_text = generate_zakhod_report_text(df, target_group)
        post_key = uuid4().hex
        cached_text_posts[post_key] = report_text if target_group == "47" else None

        send_markup = InlineKeyboardMarkup(
            inline_keyboard=[[InlineKeyboardButton(text="📤 Отправить в группу", callback_data=f"send_text_group:{post_key}")]]
        )

        chunks = split_text(report_text)
        for i, chunk in enumerate(chunks):
            await message.answer(chunk, parse_mode="HTML", reply_markup=send_markup if i == len(chunks)-1 else None)
    except Exception as e:
        await message.answer(f"❌ Ошибка при расчете отчета по заходам: {e}")
    finally:
        await state.clear()

def fmt_int_space(val) -> str:
    return f"{int(round(val)):,}".replace(",", " ")

def fmt_pct_comma(val) -> str:
    return f"{val:.2f}%".replace(".", ",")

def generate_zakhod_report_text(df_raw: pd.DataFrame, target_group: str, *, focus=False):
    df = df_raw.copy()
    df.columns = [str(c).strip() for c in df.columns]

    col_op = find_column(df, ["оператор", "фио"])
    col_resp = find_column(df, ["ответствен"])
    col_zakhod = next((c for c in df.columns if "всего заходов" in c.lower() and "%" not in c.lower()), None)
    col_not_eval = find_column(df, ["не удалось"])
    col_zakhod_pct = next((c for c in df.columns if "всего заходов" in c.lower() and "%" in c.lower()), None)
    col_calls = find_column(df, ["всего звонков", "звонков"])

    if not col_resp or not col_zakhod or not col_calls or not col_not_eval:
        raise ValueError("В файле не найдены обязательные столбцы (Ответственный, Всего заходов, Всего звонков).")

    df = df[df[col_resp].notnull()].copy()
    df = df[~df[col_resp].astype(str).str.lower().str.contains("итого")]
    if col_op:
        df = df[~df[col_op].astype(str).str.lower().str.contains("итого")]

    df["zakhod_num"] = df[col_zakhod].apply(clean_num_val)
    df["not_eval_num"] = df[col_not_eval].apply(clean_num_val) if col_not_eval else 0
    df["calls_num"] = df[col_calls].apply(clean_num_val)

    def parse_op_pct(row):
        if col_zakhod_pct and pd.notnull(row[col_zakhod_pct]):
            val = clean_num_val(row[col_zakhod_pct])
            return percent_value(row[col_zakhod_pct])
        eval_calls = row["calls_num"] - row["not_eval_num"]
        return (row["zakhod_num"] / eval_calls * 100) if eval_calls > 0 else 0.0

    df["op_pct"] = df.apply(parse_op_pct, axis=1)

    def extract_group_info(resp_str):
        s = str(resp_str).strip()
        m_num = re.search(r"(\d+)", s)
        g_num = m_num.group(1) if m_num else s
        m_lead = re.search(r"\((.*?)\)", s)
        g_lead = m_lead.group(1).strip() if m_lead else ""
        return g_num, g_lead

    parsed_info = df[col_resp].apply(extract_group_info)
    df["group_num"] = [x[0] for x in parsed_info]
    df["group_lead"] = [x[1] for x in parsed_info]

    groups_summary = []
    for g_num, g_df in df.groupby("group_num"):
        lead = g_df["group_lead"].iloc[0]
        tot_zakhod = g_df["zakhod_num"].sum()
        tot_not_eval = g_df["not_eval_num"].sum()
        tot_calls = g_df["calls_num"].sum()
        eval_calls = tot_calls - tot_not_eval
        pct = (tot_zakhod / eval_calls * 100) if eval_calls > 0 else 0.0

        groups_summary.append({
            "group_num": str(g_num),
            "lead": lead,
            "zakhod": tot_zakhod,
            "eval_calls": eval_calls,
            "calls": tot_calls,
            "pct": pct
        })

    groups_summary.sort(key=lambda x: x["pct"], reverse=True)

    medals = ["🥇", "🥈", "🥉"]
    num_emojis = ["1️⃣", "2️⃣", "3️⃣", "4️⃣", "5️⃣", "6️⃣", "7️⃣", "8️⃣", "9️⃣", "🔟"]

    lines = [
        "📊 <b>ОБНОВЛЕННЫЙ СРЕЗ ПО ЗАХОДАМ</b> 📊\n",
        "Заход в скрипт — обязательное условие на каждом звонке. Смотрим актуальную расстановку между группами:\n"
    ]

    target_idx = None
    for idx, g in enumerate(groups_summary):
        rank = idx + 1
        icon = medals[idx] if idx < len(medals) else (num_emojis[idx] if idx < len(num_emojis) else f"{rank}.")
        lead_part = f" ({g['lead']})" if g["lead"] else ""
        lines.append(f"{icon} {rank} место — <b>{g['group_num']} группа</b>{lead_part}")
        lines.append(f"🎯 Заходы: <b>{fmt_pct_comma(g['pct'])}</b> ({fmt_int_space(g['zakhod'])} из {fmt_int_space(g['eval_calls'])} оц.) | 📞 Звонков: {fmt_int_space(g['calls'])}\n")

        if g["group_num"] == target_group:
            target_idx = idx

    if target_idx is not None:
        tg = groups_summary[target_idx]
        t_rank = target_idx + 1
        accent_parts = [f"⚡️ <b>{tg['group_num']} группа на {t_rank} месте</b> с результатом <b>{fmt_pct_comma(tg['pct'])}</b>"]

        if t_rank > 1:
            first_g = groups_summary[0]
            diff_first = first_g["pct"] - tg["pct"]
            accent_parts.append(f" — отставание от 1 места составляет <b>{fmt_pct_comma(diff_first).rstrip(chr(37))} п.п.</b>")

        if target_idx + 1 < len(groups_summary):
            next_g = groups_summary[target_idx + 1]
            diff_next = tg["pct"] - next_g["pct"]
            accent_parts.append(f", отрыв от {t_rank + 1} места — <b>+{fmt_pct_comma(diff_next).rstrip(chr(37))} п.п.</b>")

        accent_text = "".join(accent_parts) + ". Держим темп и подтягиваем заходы!\n"
        lines.append(accent_text)

    df_target = df[df["group_num"] == target_group].copy()
    if not df_target.empty and col_op:
        def short_fio(full_str):
            cleaned = clean_fio_string(full_str)
            parts = cleaned.split()
            return " ".join(parts[:2]) if len(parts) >= 2 else cleaned

        df_target["short_name"] = df_target[col_op].apply(short_fio)

        df_top5 = df_target[(df_target["calls_num"] - df_target["not_eval_num"]) > 0].sort_values(by="op_pct", ascending=False).head(5)
        if not df_top5.empty:
            lines.append(f"🔥 <b>ТОП-5 ОПЕРАТОРОВ {target_group} ГРУППЫ</b> (держат стандарт на максимум):")
            for i, (_, row) in enumerate(df_top5.iterrows()):
                rank_op = i + 1
                icon_op = medals[i] if i < len(medals) else (num_emojis[i] if i < len(num_emojis) else f"{rank_op}.")
                lines.append(
                    f"{icon_op} {rank_op} место — <b>{row['short_name']}</b>: <b>{fmt_pct_comma(row['op_pct'])}</b> "
                    f"({fmt_int_space(row['zakhod_num'])} заходов | {fmt_int_space(row['calls_num'])} зв.)"
                )
            lines.append("")

        df_low = df_target[((df_target["calls_num"] - df_target["not_eval_num"]) > 0) & (df_target["op_pct"] < 50.0)].sort_values(by="op_pct", ascending=True)
        if not df_low.empty:
            lines.append("⚠️ <b>ЗОНА ВНИМАНИЯ</b> (тянут процент группы вниз — срочно исправляем):")
            for _, row in df_low.iterrows():
                lines.append(
                    f"🔻 <b>{row['short_name']}</b>: <b>{fmt_pct_comma(row['op_pct'])}</b> "
                    f"({fmt_int_space(row['zakhod_num'])} заходов | {fmt_int_space(row['calls_num'])} зв.)"
                )

    if focus:
        evaluated = df_target["calls_num"] - df_target["not_eval_num"]
        df_target = df_target.assign(evaluated=evaluated)
        df_target = df_target[df_target["evaluated"].gt(0)].copy()
        df_target["op_pct"] = df_target["zakhod_num"] / df_target["evaluated"] * 100
        return groups_summary, df_target.sort_values("op_pct"), col_op
    return "\n".join(lines).strip()

@dp.callback_query(F.data.startswith("send_text_group:"))
async def callback_send_text_to_group(call: CallbackQuery):
    await call.answer("Отправка в группу...")
    post_key = call.data.split("send_text_group:")[1]
    text = cached_text_posts.pop(post_key, None)

    if not text:
        await call.message.answer("⚠️ Данные отчета устарели в памяти. Сформируйте срез заново.")
        return

    try:
        target = TARGET_TELEGRAM_GROUP_ID
        chunks = split_text(text)
        for index, chunk in enumerate(chunks):
            await bot.send_message(
                chat_id=target,
                text=chunk,
                parse_mode="HTML"
            )
    except Exception as e:
        cached_text_posts[post_key] = "\n\n".join(chunks[index:])
        await call.message.answer(publication_error(e), parse_mode="HTML")
        return
    await call.message.answer("✅ Срез по заходам успешно опубликован в группе!")

# ==================== ШАБЛОНЫ И ТЕГИ ====================
@dp.message(F.text == "⚙️ Редактировать шаблоны")
async def cmd_edit_templates(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("Выберите номер сообщения для редактирования:", reply_markup=get_edit_templates_keyboard())

@dp.callback_query(F.data.startswith("tmpl_edit:"))
async def callback_edit_template(call: CallbackQuery, state: FSMContext):
    msg_num = call.data.split(":")[1]
    templates = load_templates()
    current_text = templates.get(msg_num, "")

    await state.update_data(editing_msg_num=msg_num)
    await state.set_state(ReportFSM.waiting_for_template_text)

    await call.message.answer(
        f"Текущий текст для <b>Сообщения {msg_num}</b>:\n\n"
        f"{current_text}\n\n"
        "Отправьте в ответ новый текст сообщения:",
        parse_mode="HTML"
    )
    await call.answer()

@dp.message(ReportFSM.waiting_for_template_text)
async def process_new_template_text(message: Message, state: FSMContext):
    data = await state.get_data()
    msg_num = data.get("editing_msg_num")

    if msg_num:
        templates = load_templates()
        new_text = message.html_text.strip() if hasattr(message, "html_text") and message.html_text else message.text.strip()
        templates[msg_num] = new_text
        save_templates(templates)

        await message.answer(
            f"✅ Текст для <b>Сообщения {msg_num}</b> успешно сохранен!\n\n{new_text}",
            parse_mode="HTML",
            reply_markup=main_kb
        )

    await state.clear()

@dp.message(F.text == "Загрузить базу тегов")
async def cmd_load_tags(message: Message, state: FSMContext):
    await message.answer("Отправьте Excel-файл с тегами.\n1-й столбец: ФИО, 2-й столбец: @username.")
    await state.set_state(ReportFSM.waiting_for_tags_file)

@dp.message(ReportFSM.waiting_for_tags_file, F.document)
async def process_tags_file(message: Message, state: FSMContext):
    try:
        file = await bot.get_file(message.document.file_id)
        downloaded = await bot.download_file(file.file_path)
        df_tags = pd.read_excel(io.BytesIO(downloaded.read()))

        tags_dict = {}
        for _, row in df_tags.iterrows():
            fio = str(row.iloc[0]).strip()
            tag = str(row.iloc[1]).strip()
            if fio and fio.lower() != "nan":
                tags_dict[fio] = tag if tag.lower() != "nan" else ""

        with open("tags.json", "w", encoding="utf-8") as f:
            json.dump(tags_dict, f, ensure_ascii=False, indent=2)

        await message.answer(f"✅ База тегов обновлена! Загружено контактов: {len(tags_dict)}", reply_markup=main_kb)
    except Exception as e:
        await message.answer(f"❌ Ошибка при чтении файла: {e}")
    finally:
        await state.clear()

# ==================== ВЕТКА НАСТАВНИКОВ ====================
@dp.message(F.text == "Срез для наставников")
async def start_mentor_flow(message: Message, state: FSMContext):
    await state.clear()
    help_text = (
        "Введите привязку Наставников и Операторов (можно в одну строку через точку или с новой строки).\n\n"
        "<b>Пример:</b>\n"
        "<code>Шалунова Мишель: Кафиан Алина. Лазарева Вероника: Денисюк, Гаджикеримова</code>"
    )
    await message.answer(help_text, parse_mode="HTML")
    await state.set_state(ReportFSM.waiting_for_mentor_mappings)

@dp.message(ReportFSM.waiting_for_mentor_mappings)
async def process_mentor_mappings(message: Message, state: FSMContext):
    raw_text = message.text.replace("\n", ".").replace(";", ".")
    blocks = [b.strip() for b in raw_text.split(".") if ":" in b]

    if not blocks:
        await message.answer(
            "Не найден формат `Наставник: Операторы`. Пример:\n"
            "<code>Шалунова Мишель: Кафиан Алина. Лазарева Вероника: Денисюк, Гаджикеримова</code>",
            parse_mode="HTML"
        )
        return

    mentor_map = []
    for block in blocks:
        mentor, ops_str = block.split(":", 1)
        mentor_clean = mentor.strip()
        ops = [op.strip() for op in ops_str.split(",") if op.strip()]
        for op in ops:
            mentor_map.append({"mentor": mentor_clean, "op_query": op})

    user_sessions[message.from_user.id] = {"mentor_map": mentor_map}
    await message.answer(f"Принято связок: {len(mentor_map)}.\nТеперь отправьте Excel-файл <b>«ДО»</b>:", parse_mode="HTML")
    await state.set_state(ReportFSM.waiting_for_mentor_file_before)

@dp.message(ReportFSM.waiting_for_mentor_file_before, F.document)
async def handle_mentor_file_before(message: Message, state: FSMContext):
    file = await bot.get_file(message.document.file_id)
    downloaded = await bot.download_file(file.file_path)
    df_before = pd.read_excel(io.BytesIO(downloaded.read()))

    session = user_sessions.setdefault(message.from_user.id, {})
    session["df_before"] = df_before
    await message.answer("Файл «ДО» сохранён. Теперь отправьте Excel-файл <b>«ПОСЛЕ»</b>:", parse_mode="HTML")
    await state.set_state(ReportFSM.waiting_for_mentor_file_after)

@dp.message(ReportFSM.waiting_for_mentor_file_after, F.document)
async def handle_mentor_file_after(message: Message, state: FSMContext):
    file = await bot.get_file(message.document.file_id)
    downloaded = await bot.download_file(file.file_path)
    df_after = pd.read_excel(io.BytesIO(downloaded.read()))

    session = user_sessions.setdefault(message.from_user.id, {})
    df_before = session.get("df_before")
    mentor_map = session.get("mentor_map", [])

    await message.answer("Генерирую срез для наставников...")
    try:
        image_bytes, df_result = generate_mentor_report(mentor_map, df_before, df_after)
        await message.answer_photo(
            photo=BufferedInputFile(image_bytes.read(), filename="mentors_report.jpg"),
            caption="🏆 Срез для наставников готов",
            reply_markup=main_kb
        )
    except Exception as e:
        await message.answer(f"❌ Ошибка генерации таблицы: {e}", reply_markup=main_kb)
    finally:
        await state.clear()

def clean_num_val(val, default=0.0):
    if pd.isnull(val):
        return default
    v = str(val).replace("%", "").replace(",", ".").replace(" ", "").strip()
    try:
        return float(v)
    except Exception:
        return default

def find_column(df, patterns):
    for col in df.columns:
        col_str = str(col).lower()
        if any(p.lower() in col_str for p in patterns):
            return col
    return None

def generate_mentor_report(mentor_map, df_before, df_after):
    for df in [df_before, df_after]:
        df.columns = [str(c).strip() for c in df.columns]

    col_fio_b = find_column(df_before, ["фио", "сотрудник", "оператор"])
    col_fio_a = find_column(df_after, ["фио", "сотрудник", "оператор"])
    col_cat_b = find_column(df_before, ["категор"])
    col_cat_a = find_column(df_after, ["категор"])
    col_cr_b = find_column(df_before, ["% успешных", "конверс", "cr"])
    col_cr_a = find_column(df_after, ["% успешных", "конверс", "cr"])
    col_vsego_b = find_column(df_before, ["всего", "звонков"])
    col_vsego_a = find_column(df_after, ["всего", "звонков"])
    col_smen_b = find_column(df_before, ["смен"])
    col_smen_a = find_column(df_after, ["смен"])
    col_dozvon_b = find_column(df_before, ["дозвон"])
    col_dozvon_a = find_column(df_after, ["дозвон"])
    col_id = find_column(df_after, ["id", "айди"]) or find_column(df_before, ["id", "айди"])
    col_zp_a = find_column(df_after, ["зп", "за период", "оплата"])

    rows = []
    for item in mentor_map:
        mentor = item["mentor"]
        op_query = item["op_query"].lower()

        sub_a = df_after[df_after[col_fio_a].astype(str).str.lower().str.contains(op_query, na=False, regex=False)] if col_fio_a else pd.DataFrame()
        sub_b = df_before[df_before[col_fio_b].astype(str).str.lower().str.contains(op_query, na=False, regex=False)] if col_fio_b else pd.DataFrame()

        row_a = sub_a.iloc[0] if len(sub_a) == 1 else None
        row_b = sub_b.iloc[0] if len(sub_b) == 1 else None

        fio_op = ""
        if row_a is not None:
            fio_op = str(row_a[col_fio_a])
        elif row_b is not None:
            fio_op = str(row_b[col_fio_b])
        else:
            fio_op = item["op_query"]

        id_val = ""
        if col_id:
            if row_a is not None and pd.notnull(row_a.get(col_id)):
                id_val = str(row_a[col_id]).replace(".0", "")
            elif row_b is not None and pd.notnull(row_b.get(col_id)):
                id_val = str(row_b[col_id]).replace(".0", "")

        cat_b = clean_num_val(row_b[col_cat_b], 4.0) if row_b is not None and col_cat_b else 4.0
        cr_b = clean_num_val(row_b[col_cr_b], 0.0) if row_b is not None and col_cr_b else 0.0
        cr_b = percent_value(row_b[col_cr_b]) if row_b is not None and col_cr_b else float("nan")
        vsego_b = clean_num_val(row_b[col_vsego_b], 0) if row_b is not None and col_vsego_b else 0
        smen_b = clean_num_val(row_b[col_smen_b], 1) if row_b is not None and col_smen_b else 1
        smen_b = 1 if smen_b <= 0 else smen_b
        zv_smena_b = vsego_b / smen_b
        dozvon_b = clean_num_val(row_b[col_dozvon_b], 0.0) if row_b is not None and col_dozvon_b else 0.0
        dozvon_b = percent_value(row_b[col_dozvon_b]) if row_b is not None and col_dozvon_b else float("nan")

        cat_a = clean_num_val(row_a[col_cat_a], 4.0) if row_a is not None and col_cat_a else 4.0
        cr_a = clean_num_val(row_a[col_cr_a], 0.0) if row_a is not None and col_cr_a else 0.0
        cr_a = percent_value(row_a[col_cr_a]) if row_a is not None and col_cr_a else float("nan")
        vsego_a = clean_num_val(row_a[col_vsego_a], 0) if row_a is not None and col_vsego_a else 0
        smen_a = clean_num_val(row_a[col_smen_a], 1) if row_a is not None and col_smen_a else 1
        smen_a = 1 if smen_a <= 0 else smen_a
        zv_smena_a = vsego_a / smen_a
        dozvon_a = clean_num_val(row_a[col_dozvon_a], 0.0) if row_a is not None and col_dozvon_a else 0.0
        dozvon_a = percent_value(row_a[col_dozvon_a]) if row_a is not None and col_dozvon_a else float("nan")

        zp_a = clean_num_val(row_a[col_zp_a], 0.0) if row_a is not None and col_zp_a else 0.0

        valid_pair = row_a is not None and row_b is not None and col_cat_a and col_cat_b and pd.notna(row_a[col_cat_a]) and pd.notna(row_b[col_cat_b])
        if valid_pair and col_id:
            valid_pair = pd.notna(row_a.get(col_id)) and row_a.get(col_id) == row_b.get(col_id)
        prirost = cat_b - cat_a if valid_pair else 0
        steps_05 = math.floor(prirost / 0.5) if prirost > 0 else 0
        payout_pct = steps_05 * 0.10

        zp_ns_str = "-"
        if payout_pct >= 0.10 and zp_a > 0:
            zp_ns_str = f"{int(round(zp_a * payout_pct))}"

        rows.append({
            "ФИО НС": mentor,
            "ID": id_val,
            "ФИО Оператора": fio_op,
            "Категория\nДО": f"{cat_b:.2f}".replace(".", ","),
            "Конверсия\nДО": f"{cr_b:.2f}%".replace(".", ","),
            "Звонков в\nсмену ДО": f"{int(round(zv_smena_b))}",
            "% дозвона\nДО": f"{dozvon_b:.2f}%".replace(".", ","),
            "Категория": f"{cat_a:.2f}".replace(".", ","),
            "Конверсия": f"{cr_a:.2f}%".replace(".", ","),
            "Звонков в\nсмену": f"{int(round(zv_smena_a))}",
            "Прирост": f"{prirost:+.2f}".replace(".", ",") if valid_pair else "Нет данных",
            "ЗП НС": zp_ns_str,
            "Смен": f"{int(round(smen_a))}",
            "% дозвона": f"{dozvon_a:.2f}%".replace(".", ","),
        })

    res_df = pd.DataFrame(rows)

    fig, ax = plt.subplots(figsize=(24, len(res_df) * 0.52 + 1.8))
    ax.axis("off")

    col_widths = [0.12, 0.05, 0.22, 0.06, 0.06, 0.06, 0.06, 0.06, 0.06, 0.06, 0.06, 0.05, 0.04, 0.06]
    table = ax.table(
        cellText=res_df.values,
        colLabels=res_df.columns,
        loc="center",
        cellLoc="center",
        colWidths=col_widths,
    )
    table.auto_set_font_size(False)
    table.set_fontsize(10.5)
    table.scale(1.15, 2.3)

    blue_cols = [0, 1, 2]
    teal_cols = [3, 4, 5, 6]
    purple_cols = [7, 8, 9, 10, 11, 12, 13]

    for c_idx in range(len(res_df.columns)):
        cell = table[(0, c_idx)]
        cell.get_text().set_weight("bold")
        if c_idx in blue_cols:
            cell.set_facecolor("#2b6cb0")
            cell.get_text().set_color("white")
        elif c_idx in teal_cols:
            cell.set_facecolor("#1f6f78")
            cell.get_text().set_color("white")
        elif c_idx in purple_cols:
            cell.set_facecolor("#dcd6e8")
            cell.get_text().set_color("black")

    for r_idx in range(len(res_df)):
        table[(r_idx + 1, 0)].get_text().set_horizontalalignment("left")
        table[(r_idx + 1, 2)].get_text().set_horizontalalignment("left")
        for c_idx in range(len(res_df.columns)):
            table[(r_idx + 1, c_idx)].set_edgecolor("#cccccc")

    buf = io.BytesIO()
    plt.savefig(buf, format="jpeg", bbox_inches="tight", dpi=250)
    buf.seek(0)
    plt.close()
    return buf, res_df

# ==================== СТАНДАРТНЫЕ ОТЧЕТЫ ====================
@dp.message(ReportFSM.waiting_for_file, F.document)
async def handle_file(message: Message, state: FSMContext):
    file = await bot.get_file(message.document.file_id)
    downloaded_file = await bot.download_file(file.file_path)
    try:
        df = prepare_salary(pd.read_excel(io.BytesIO(downloaded_file.read())))
    except Exception as e:
        await message.answer(f"Ошибка файла: {e}. Загрузите корректную выгрузку.")
        return

    session = user_sessions.setdefault(message.from_user.id, {})
    recent_files[(message.from_user.id, "неделя" in session.get("type", ""))] = (df, message.document.file_name)
    await use_salary(message, state, session, df, message.document.file_name)

async def use_salary(message, state, session, df, source):
    session.update(df=df, salary_source=source)
    report_type = session.get("type", "")
    groups = sorted(set(group_numbers(df).dropna()), key=int)
    await state.set_state(ReportFSM.waiting_for_group_number)
    if "Сравнительный" in report_type:
        await message.answer("Введите номера групп для сравнения через пробел или запятую, например: 34 41 42 47.\n"
                             "Доступны: " + ", ".join(groups))
    else:
        buttons = [InlineKeyboardButton(text=g, callback_data=f"pick_group:{g}") for g in groups]
        markup = InlineKeyboardMarkup(inline_keyboard=[buttons[i:i+5] for i in range(0,len(buttons),5)]) if buttons else None
        await message.answer("Выберите группу или введите несколько через запятую:", reply_markup=markup)

@dp.callback_query(ReportFSM.waiting_for_file, F.data == "reuse_salary")
async def reuse_salary(call, state):
    await call.answer()
    session = user_sessions.get(call.from_user.id, {})
    cached = recent_files.get((call.from_user.id, "неделя" in session.get("type", "")))
    if cached:
        await call.message.answer(f"Используем: {cached[1]}")
        await use_salary(call.message, state, session, cached[0].copy(), cached[1])

@dp.callback_query(ReportFSM.waiting_for_group_number, F.data.startswith("pick_group:"))
async def pick_group(call, state):
    await call.answer()
    await apply_groups(call.message, state, call.from_user.id, [call.data.split(":",1)[1]])

@dp.message(ReportFSM.waiting_for_group_number)
async def handle_group_number(message: Message, state: FSMContext):
    groups = [g for g in re.split(r"[,;\s]+", (message.text or "").strip()) if g]
    await apply_groups(message, state, message.from_user.id, groups)

async def apply_groups(message, state, user_id, groups):
    session = user_sessions.setdefault(user_id, {})
    available = set(group_numbers(session["df"]).dropna())
    if not groups or any(g not in available for g in groups):
        await message.answer("Доступные группы: " + ", ".join(sorted(available, key=int)))
        return
    session["target_groups"] = list(dict.fromkeys(groups))
    report_type = session.get("type", "")

    if "Сравнительный" in report_type:
        try:
            for project, part, caption_groups in daily_compare_parts(session["df"], session["target_groups"]):
                await process_comparative_report(message, part, "неделя" in report_type,
                                                 daily_targets=caption_groups, daily_project=project)
        except (ValueError, KeyError, TelegramAPIError) as exc:
            await message.answer(f"Не удалось построить сравнение: {exc}")
            return
        await state.clear()
        return
    if report_type in ["Анализ группы", "Срез для группы", "Отчет в группу неделя"]:
        await ask_gp(message, session)
        await state.set_state(ReportFSM.waiting_for_gp_average)
    else:
        await message.answer("Введите Штат и Выход через пробел (например: 26 14):")
        await state.set_state(ReportFSM.waiting_for_staff_numbers)

@dp.message(ReportFSM.waiting_for_staff_numbers)
async def handle_staff_numbers(message: Message, state: FSMContext):
    try:
        parts = message.text.replace(",", " ").split()
        staff_data = []
        for i in range(0, len(parts), 2):
            if i + 1 < len(parts):
                staff_data.append((int(parts[i]), int(parts[i + 1])))

        if not staff_data:
            raise ValueError

        session = user_sessions.setdefault(message.from_user.id, {})
        session["staff_data"] = staff_data
        await ask_gp(message, session)
        await state.set_state(ReportFSM.waiting_for_gp_average)
    except ValueError:
        await message.answer("Ошибка формата. Введите пары чисел (Штат Выход) через пробел:")

async def ask_gp(message, session):
    markup = None
    if "неделя" not in session.get("type", "") and "Группа" in session["df"]:
        markup = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="Рассчитать по направлению", callback_data="auto_gp")]])
    await message.answer("Введите конверсию по ГП (например 2.51), либо рассчитайте по направлению, если файл содержит весь КЦ.", reply_markup=markup)

@dp.callback_query(ReportFSM.waiting_for_gp_average, F.data == "auto_gp")
async def auto_gp(call, state):
    await call.answer()
    session = user_sessions.get(call.from_user.id, {})
    df = session["df"]
    values = []
    for group in session["target_groups"]:
        dirs = select_group(df, group)["Группа"].dropna().unique()
        if len(dirs) != 1:
            await call.message.answer(f"Группа {group} работает по нескольким направлениям. Введите конверсию вручную.")
            return
        subset = df[df["Группа"].eq(dirs[0])]
        denom = sum(subset[c].apply(clean_num_val).sum()*sign for c,sign in [("Всего",1),("Недозвон",-1),("Некоректные",-1)])
        if session.get("type") in ("Анализ группы", "Срез для группы"):
            denom = count_human_contacts(subset)
        if len(set(group_numbers(subset).dropna())) < 2 or denom <= 0:
            await call.message.answer("Недостаточно данных по направлению. Введите конверсию вручную.")
            return
        values.append(subset["Успешные"].apply(clean_num_val).sum()/denom*100)
    await call.message.answer("Конверсия по направлению: " + ", ".join(f"{g}: {v:.2f}%" for g,v in zip(session["target_groups"],values)))
    await finish_gp(call.message, state, session, values)

@dp.message(ReportFSM.waiting_for_gp_average)
async def handle_gp_average(message: Message, state: FSMContext):
    session = user_sessions.setdefault(message.from_user.id, {})
    gp_text_cleaned = message.text.replace(",", ".").split()

    gp_averages = []
    for val in gp_text_cleaned:
        try:
            gp_averages.append(float(val))
        except ValueError:
            pass

    if not gp_averages or len(gp_averages) not in (1, len(session["target_groups"])) or any(not math.isfinite(x) or not 0 <= x <= 100 for x in gp_averages):
        await message.answer("Введите корректную конверсию от 0 до 100 (одну или по каждой группе).")
        return
    await finish_gp(message, state, session, gp_averages)

async def finish_gp(message, state, session, gp_averages):
    session["gp_averages"] = gp_averages
    await process_report(message, state, session)

def parse_time_seconds_global(val):
    if pd.isnull(val):
        return 0
    if isinstance(val, timedelta):
        return val.total_seconds()
    if isinstance(val, datetime_time):
        return val.hour * 3600 + val.minute * 60 + val.second
    v = str(val).strip()
    try:
        if v.startswith("1900-01-"):
            d_str, t_str = v.split(" ")
            days = int(d_str.split("-")[2])
            h, m, s = map(float, t_str.split(":"))
            return days * 24 * 3600 + h * 3600 + m * 60 + s
        elif "day" in v:
            parts = v.split(" ")
            days = int(parts[0])
            h, m, s = map(float, parts[-1].split(":"))
            return days * 24 * 3600 + h * 3600 + m * 60 + s
        parts = v.split(":")
        if len(parts) >= 3:
            return float(parts[0]) * 3600 + float(parts[1]) * 60 + float(parts[2])
    except Exception:
        pass
    return 0

def format_seconds_global(seconds):
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = round(seconds % 60)
    if s == 60:
        s, m = 0, m + 1
    if m == 60:
        m, h = 0, h + 1
    return f"{h:02d}:{m:02d}:{s:02d}"

def admin_inactivity_alert(df, now):
    if "Последнее действие" not in df:
        return None

    inactive = []
    for _, row in df.iterrows():
        value = row["Последнее действие"]
        if not isinstance(value, (str, datetime)):
            continue
        if isinstance(value, str) and not re.search(r"\d{4}[-./]\d{1,2}[-./]\d{1,2}|\d{1,2}[-./]\d{1,2}[-./]\d{4}", value):
            continue
        day_first = isinstance(value, str) and bool(re.match(r"\s*\d{1,2}[./-]", value))
        last = pd.to_datetime(value, dayfirst=day_first, errors="coerce")
        if pd.isna(last):
            continue
        last = last.tz_localize(now.tzinfo) if last.tzinfo is None else last.tz_convert(now.tzinfo)
        elapsed = (now - last).total_seconds()
        if elapsed > 3600:
            inactive.append((elapsed, clean_fio_string(row["ФИО"]), last))

    if not inactive:
        return None

    lines = [f"⚠️ <b>ВНИМАНИЕ — больше часа с последнего действия</b>\nПроверка в {now:%H:%M} МСК"]
    for elapsed, name, last in sorted(inactive, key=lambda item: (-item[0], item[1])):
        stamp = last.strftime("%H:%M:%S" if last.date() == now.date() else "%d.%m %H:%M:%S")
        lines.append(f"• {html.escape(name)} — {stamp} · прошло {format_seconds_global(elapsed)}")
    return "\n".join(lines)


async def process_report(message: Message, state: FSMContext, session: dict):
    df_all = prepare_salary(session["df"])
    target_groups = session.get("target_groups", ["47"])
    gp_averages = session.get("gp_averages", [0.0])
    staff_data = session.get("staff_data", [(1, 1)])
    report_type = session.get("type", "")
    admin_check_time = None
    if report_type == "Срез для админки":
        now = datetime.now(ZoneInfo("Europe/Moscow"))
        period = salary_period(session.get("salary_source"))
        if now.time() < datetime_time(16, 0) and (period is None or period[-1] == now.date().isoformat()):
            admin_check_time = now


    df_all.columns = [str(c).strip() for c in df_all.columns]
    rename_dict = {}
    for col in df_all.columns:
        c_low = col.lower()
        if "период" in c_low or "зп" in c_low or "за период" in c_low:
            rename_dict[col] = "ЗП"
        elif "категор" in c_low:
            rename_dict[col] = "Категория"
        elif "последнее" in c_low:
            rename_dict[col] = "Последнее действие"
    df_all.rename(columns=rename_dict, inplace=True)

    for idx, target_group in enumerate(target_groups):
        gp_avg_val = gp_averages[idx] if idx < len(gp_averages) else gp_averages[-1]
        gp_avg_text = f"{gp_avg_val:.2f}"
        shtat, smena = staff_data[idx] if idx < len(staff_data) else staff_data[-1]

        df_target_full = select_group(df_all, target_group)

        if df_target_full.empty:
            await message.answer(f"Нет данных по группе {target_group}.")
            continue

        if report_type == "Анализ группы":
            analysis_text = generate_analysis_text(df_target_full, gp_avg_val, target_group)
            for chunk in split_text(analysis_text):
                await message.answer(chunk, parse_mode="HTML")
            continue

        def safe_sum_name(df, substr):
            col = next((c for c in df.columns if substr.lower() in str(c).lower()), None)
            if not col:
                return 0
            s = df[col].astype(str).str.replace(r"\s+", "", regex=True).str.replace(",", ".").str.replace("%", "")
            return pd.to_numeric(s, errors="coerce").sum()

        try:
            sum_usp = safe_sum_name(df_target_full, "успешные")
            sum_vsego = safe_sum_name(df_target_full, "всего")
            sum_nedozvon = safe_sum_name(df_target_full, "недозвон")
            sum_nekor = safe_sum_name(df_target_full, "некор")
            sum_prinyatye = sum_vsego - sum_nedozvon - sum_nekor
            real_avg_usp = (sum_usp / sum_prinyatye * 100) if sum_prinyatye > 0 else None
        except Exception:
            real_avg_usp = None

        try:
            sum_vsego = safe_sum_name(df_target_full, "всего")
            sum_nedozvon = safe_sum_name(df_target_full, "недозвон")
            real_avg_dozvon = ((sum_vsego - sum_nedozvon) / sum_vsego * 100) if sum_vsego > 0 else None
        except Exception:
            real_avg_dozvon = None

        if report_type == "Срез для группы":
            sum_vsego = df_target_full["Всего"].map(clean_num_val).sum()
            sum_usp = df_target_full["Успешные"].map(clean_num_val).sum()
            contacts = count_human_contacts(df_target_full)
            real_avg_usp = 100 * sum_usp / contacts if contacts > 0 else None
            real_avg_dozvon = 100 * contacts / sum_vsego if sum_vsego > 0 else None

        is_weekly_group = (report_type == "Отчет в группу неделя")
        averages = group_averages(df_target_full, is_weekly_group)

        # Для недельного среза нормируем показатели каждого оператора на количество его смен
        if is_weekly_group:
            col_smen = next((c for c in df_target_full.columns if "смен" in str(c).lower()), None)
            if col_smen:
                smen_series = pd.to_numeric(df_target_full[col_smen].astype(str).str.replace(",", "."), errors="coerce").fillna(1)
                if (smen_series <= 0).any():
                    raise ValueError("В недельном файле есть оператор без смен")

                for num_col in ["Успешные", "Всего", "ЗП"]:
                    if num_col in df_target_full.columns:
                        vals = pd.to_numeric(df_target_full[num_col].astype(str).str.replace(r"\s+", "", regex=True).str.replace(",", "."), errors="coerce").fillna(0)
                        df_target_full[num_col] = vals / smen_series

                for time_col in ["Рабочее время", "Время перерывов"]:
                    if time_col in df_target_full.columns:
                        secs = df_target_full[time_col].apply(parse_time_seconds_global)
                        avg_secs = secs / smen_series
                        df_target_full[time_col] = avg_secs.apply(format_seconds_global)

        columns_to_keep = [
            "ФИО",
            "Рабочее время",
            "Время перерывов",
            "% у рабочего места",
            "% дозвона до человека",
            "% успешных по дозвону",
            "Успешные",
            "Всего",
            "Категория",
            "ЗП",
        ]

        if report_type not in ["Срез для группы", "Отчет в группу неделя"]:
            if "Последнее действие" in df_all.columns:
                columns_to_keep.append("Последнее действие")

        existing_cols = [c for c in columns_to_keep if c in df_target_full.columns]
        df_target = df_target_full[existing_cols]

        image_bytes = render_dataframe_to_image(df_target, gp_avg_val, real_avg_usp, real_avg_dozvon, averages, f"Группа {target_group} | {'Неделя · на смену' if is_weekly_group else 'Дневной срез'}")
        image_data = image_bytes.getvalue()

        if is_weekly_group:
            weekly_caption = f"📅 <b>Недельный срез по группе {target_group}</b> (в пересчёте на 1 смену)\nКонва по ГП: <b>{gp_avg_text}%</b>"
            post_key = uuid4().hex
            cached_group_posts[post_key] = {"img": image_data, "text": weekly_caption, "group": target_group, "owner": message.chat.id}

            send_markup = InlineKeyboardMarkup(
                inline_keyboard=[[InlineKeyboardButton(text="📤 Отправить в группу", callback_data=f"send_group:{post_key}")], [InlineKeyboardButton(text="✏️ Изменить текст", callback_data=f"edit_caption:{post_key}")]]
            )

            await message.answer_photo(
                photo=BufferedInputFile(image_data, filename="weekly_slice.png"),
                caption=weekly_caption,
                parse_mode="HTML",
                reply_markup=send_markup,
            )
            continue

        if report_type == "Срез для группы":
            group_post_text = build_group_message_text(
                target_group, sum_vsego, sum_usp, real_avg_usp, gp_avg_val, averages["Рабочее время"]
            )
            post_key = uuid4().hex
            post = {
                "img": image_data, "text": group_post_text, "group": target_group, "owner": message.chat.id,
                "alternate_text": build_stars_message(df_target_full, target_group, real_avg_usp, gp_avg_val),
                "stars_active": False,
            }
            cached_group_posts[post_key] = post
            await message.answer_photo(
                photo=BufferedInputFile(image_data, filename="group_slice.png"),
                caption=group_post_text,
                parse_mode="HTML",
                reply_markup=group_post_keyboard(post_key, post),
            )
        else:
            admin_report_text = generate_admin_text(df_all, shtat, smena, gp_avg_text, real_avg_usp, real_avg_dozvon, target_group)
            if admin_check_time is not None:
                alert = admin_inactivity_alert(df_target_full, admin_check_time)
                if alert:
                    admin_report_text += "\n\n" + alert
            await answer_report_card(message, image_data, admin_report_text,
                                     filename="admin_slice.png", parse_mode="HTML")

    await state.clear()

def build_group_message_text(group, calls, successful, conversion, gp_average, work_time):
    def percent(value):
        return f"{value:.2f}".replace(".", ",")

    lines = [
        f"📊 <b>Срез · группа {group}</b>",
        f"Обработали <b>{fmt_int_space(calls)}</b> заявок, успешных — <b>{fmt_int_space(successful)}</b>.",
        f"Среднее рабочее время на оператора — <b>{work_time}</b>.",
    ]
    benchmark = f"По ГП — <b>{percent(gp_average)}%</b>."
    if conversion is None:
        lines.extend([f"Конверсия по дозвону — нет данных. {benchmark}",
                      "Фокус на смену — проверить данные по дозвонам и продолжить обработку заявок."])
    else:
        difference = round(conversion, 2) - round(gp_average, 2)
        lines.append(f"Конверсия по дозвону — <b>{percent(conversion)}%</b>. {benchmark}")
        if difference < 0:
            lines.append(f"До уровня ГП — <b>{percent(abs(difference))} п. п.</b>")
            lines.append("Фокус на смену — разобрать с наставником дозвоны без успеха и отработать частое возражение.")
        else:
            if difference > 0:
                lines.append(f"Выше уровня ГП на <b>{percent(difference)} п. п.</b>")
            lines.append("Фокус на смену — удерживаем конверсию и темп обработки до конца смены.")
    return "\n".join(lines)


def build_stars_message(df, group, conversion, gp_average):
    group_percent = fmt_pct_comma(conversion) if conversion is not None else "нет данных"
    lines = [
        f"⭐ <b>Звёздочки по успешкам · группа {group}</b>",
        f"Конверсия по дозвону по ГП — <b>{fmt_pct_comma(gp_average)}</b>",
        f"Конверсия по дозвону по {group}-й группе — <b>{group_percent}</b>",
        "",
    ]
    tags = get_tags_map()
    leaders = df.assign(success_count=df["Успешные"].map(clean_num_val))
    leaders = leaders.loc[leaders["success_count"].gt(0)].nlargest(5, "success_count")
    for icon, (_, row) in zip(("⭐", "🌟", "✨", "⭐", "⭐"), leaders.iterrows()):
        operator = get_tag_for_fio(row["ФИО"], tags)[:80]
        lines.append(f"{icon} {html.escape(operator)} — <b>{fmt_int_space(row['success_count'])}</b>")
    if leaders.empty:
        lines.append("За этот срез успешных заявок пока нет.")
    lines.extend([
        "",
        "Выходы открыты строго с <b>8:00 по МСК</b>, раньше не выходим!!!",
        "Стараемся все выйти раньше <b>9:30</b>, дабы набрать больше успешных, подтянуть % заходов, "
        "обработать больше заявок, ну и баблишка насобирать.",
        "",
        "Всем спасибо за смену, добрых снов ❤️",
    ])
    return "\n".join(lines)


def group_post_keyboard(key, post):
    rows = [
        [InlineKeyboardButton(text="📤 Отправить в группу", callback_data=f"send_group:{key}")],
        [InlineKeyboardButton(text="✏️ Изменить текст", callback_data=f"edit_caption:{key}")],
    ]
    if "alternate_text" in post:
        label = "📊 Автоматический текст" if post["stars_active"] else "⭐ Сообщение 6 · Звёздочки"
        rows.insert(0, [InlineKeyboardButton(text=label, callback_data=f"switch_slice:{key}")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


@dp.callback_query(F.data.startswith("switch_slice:"))
async def switch_group_post_caption(call: CallbackQuery, state: FSMContext):
    key = call.data.split(":", 1)[1]
    post = cached_group_posts.get(key)
    if not post or post.get("owner") != call.from_user.id or "alternate_text" not in post:
        await call.answer("Срез недоступен", show_alert=True)
        return
    await call.answer()
    updated = {**post, "text": post["alternate_text"], "alternate_text": post["text"],
               "stars_active": not post["stars_active"]}
    await call.message.edit_caption(caption=updated["text"], parse_mode="HTML",
                                    reply_markup=group_post_keyboard(key, updated))
    if cached_group_posts.get(key) is post:
        post.update(updated)
    if (await state.get_data()).get("caption_key") == key:
        await state.clear()


@dp.callback_query(F.data.startswith("edit_caption:"))
async def edit_caption(call, state):
    key = call.data.split(":",1)[1]
    post = cached_group_posts.get(key)
    if not post or post.get("owner") != call.from_user.id:
        await call.answer("Срез недоступен", show_alert=True)
        return
    await call.answer()
    await state.set_state(ReportFSM.waiting_for_caption)
    await state.update_data(caption_key=key, caption_message=call.message.message_id)
    await call.message.answer("Отправьте новый текст подписи целиком (до 1024 символов).")

@dp.message(ReportFSM.waiting_for_caption, F.text)
async def save_caption(message, state):
    data = await state.get_data()
    post = cached_group_posts.get(data.get("caption_key"))
    if not post or post.get("owner") != message.from_user.id:
        await state.clear()
        await message.answer("Срез недоступен.")
        return
    if len(message.text.encode("utf-16-le"))//2 > 1024:
        await message.answer("Подпись слишком длинная. Сократите текст.")
        return
    text = html.escape(message.text)
    key = data["caption_key"]
    markup = group_post_keyboard(key, post)
    await bot.edit_message_caption(chat_id=message.chat.id, message_id=data["caption_message"], caption=text, parse_mode="HTML", reply_markup=markup)
    post["text"] = text
    await state.clear()
    await message.answer("Подпись обновлена.")

@dp.callback_query(F.data.startswith("send_group:"))
async def callback_send_to_group(call: CallbackQuery):
    await call.answer("Отправка в группу...")
    post_key = call.data.split("send_group:")[1]
    post_data = cached_group_posts.get(post_key)

    if not post_data:
        await call.message.answer("⚠️ Данные среза устарели в памяти. Сгенерируйте срез заново.")
        return

    if post_data.get("owner") != call.from_user.id:
        await call.message.answer("Это не ваш срез.")
        return
    if post_data.get("group") != "47":
        await call.message.answer("Для этой группы чат публикации не настроен. Перешлите срез вручную.")
        return
    post_data = cached_group_posts.pop(post_key, None)
    if not post_data:
        return
    text = post_data["text"]
    img = post_data["img"]

    try:
        await bot.send_photo(
            chat_id=TARGET_TELEGRAM_GROUP_ID,
            photo=BufferedInputFile(img, filename="report.png"),
            caption=text,
            parse_mode="HTML",
        )
    except Exception as e:
        cached_group_posts[post_key] = post_data
        await call.message.answer(publication_error(e), parse_mode="HTML")
        return
    await call.message.answer("✅ Успешно опубликовано в группе единым сообщением под фото!")
    try:
        await call.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass

def operator_benchmarks(peers):
    shifts = peers["Смен"].map(clean_num_val)
    active = peers.loc[shifts.gt(0)]
    benchmarks = {}
    for column in ("Рабочее время", "Всего"):
        valid = active[column].notna()
        values = active.loc[valid, column]
        total_shifts = shifts.loc[values.index].sum()
        parse = parse_time_seconds_global if column == "Рабочее время" else clean_num_val
        benchmarks[column] = values.map(parse).sum() / total_shifts if total_shifts else 0
    return benchmarks


def operator_card(row, benchmarks, conversion_goal, *, include_focus=True):
    def number(column):
        return clean_num_val(row.get(column), float("nan"))

    def display(value, digits=0):
        if pd.isna(value):
            return "—"
        return f"{value:,.{digits}f}".replace(",", " ").replace(".", ",")

    shifts, calls, success = (number(col) for col in ("Смен", "Всего", "Успешные"))
    income = number("За период") if "За период" in row else number("ЗП")
    work = row.get("Рабочее время")
    seconds = parse_time_seconds_global(work) if pd.notna(work) else float("nan")
    hours = format_seconds_global(seconds) if pd.notna(seconds) else "—"
    conv = percent_value(row.get("% успешных по дозвону"))
    if calls == 0 or number("% дозвона до человека") == 0:
        conv = float("nan")
    pct = display(conv, 2) + "%" if pd.notna(conv) else "—"
    name = html.escape(clean_fio_string(row["ФИО"]))
    metrics = (f"<b>{name}</b> · смен: {display(shifts)}\n"
               f"Рабочее время: {hours} · ЗП: {display(income, 2)} ₽\n"
               f"Заявок: {display(calls)} · успешных: {display(success)} · конверсия по дозвону: {pct}")
    if not include_focus:
        return metrics
    if not shifts > 0:
        focus = "Проверить учёт смен: нет отработанных смен для сравнения."
    elif calls == 0:
        focus = "Проверить доступ к заявкам: за период ни одной обработки."
    elif pd.notna(conv) and conv < conversion_goal:
        focus = (f"Подтянуть конверсию до {display(conversion_goal, 2)}%. "
                 "Разобрать с наставником дозвоны без успеха и отработать частое возражение.")
    elif seconds / shifts < benchmarks["Рабочее время"]:
        focus = (f"Подтянуть рабочее время: сейчас {format_seconds_global(seconds / shifts)} за смену, "
                 f"ориентир {format_seconds_global(benchmarks['Рабочее время'])}.")
    elif calls / shifts < benchmarks["Всего"]:
        focus = (f"Подтянуть обработку: сейчас {display(calls / shifts)} заявок за смену, "
                 f"ориентир {display(benchmarks['Всего'])}.")
    elif pd.isna(conv) or pd.isna(seconds) or pd.isna(calls):
        focus = "Проверить данные по времени, заявкам и дозвонам для оценки."
    else:
        focus = "Удерживать текущую конверсию и объём обработки."
    return f"{metrics}\n→ {focus}"


def generate_analysis_text(df, gp_avg, target_group):
    if df.empty:
        return f"Нет данных по группе {target_group}."
    benchmarks = operator_benchmarks(df)
    cards = [operator_card(row, benchmarks, gp_avg) for _, row in df.sort_values("ФИО").iterrows()]
    header = f"<b>Анализ операторов · группа {target_group}</b>\nОриентир по конверсии ГП: {gp_avg:.2f}%"
    return "\n\n".join([header.replace(".", ","), *cards])


def generate_admin_text(df_all, shtat, smena, gp_avg, real_avg_usp=None, real_avg_dozvon=None, target_group="47"):
    df = select_group(df_all, target_group)
    if df.empty:
        return f"Нет данных по {target_group} группе."

    def clean_pct(col):
        res = pd.to_numeric(df[col].astype(str).str.replace("%", "").str.replace(",", "."), errors="coerce")
        return df[col].apply(percent_value)

    avg_usp_dozvon = real_avg_usp if real_avg_usp is not None else clean_pct("% успешных по дозвону").mean()
    avg_dozvon = real_avg_dozvon if real_avg_dozvon is not None else clean_pct("% дозвона до человека").mean()
    avg_rab_mesto_series = clean_pct("% у рабочего места")
    avg_rab_mesto = avg_rab_mesto_series.mean()

    avg_usp = pd.to_numeric(df["Успешные"], errors="coerce").mean()
    vsego_series = pd.to_numeric(df["Всего"], errors="coerce")
    avg_vsego = vsego_series.mean()

    fact_vyhod_count = len(df)
    plan_vyhod = (smena / shtat) * 100 if shtat > 0 else 0
    fact_vyhod = (fact_vyhod_count / shtat) * 100 if shtat > 0 else 0

    over_100_calls = len(df[vsego_series >= 100])
    kpp_count = len(df[(avg_rab_mesto_series > 0) & (avg_rab_mesto_series <= 80)])

    total_seconds = df["Рабочее время"].apply(parse_time_seconds_global).sum() if "Рабочее время" in df.columns else 0
    avg_seconds = total_seconds / fact_vyhod_count if fact_vyhod_count > 0 else 0
    prod_hours_str = format_seconds_global(avg_seconds).lstrip("0")
    if prod_hours_str.startswith(":"):
        prod_hours_str = "0" + prod_hours_str

    admin_report = f"""<b>КЦ УД {target_group} Солянка прочее</b>
% усп. по дозвону - <b>{avg_usp_dozvon:.2f}%</b>
% дозвон до человека - <b>{avg_dozvon:.0f}%</b>
% у рабочего места - <b>{avg_rab_mesto:.1f}</b>
Среднее количество усп: <b>{avg_usp:.2f}</b>
Заявок на оператора: <b>{avg_vsego:.2f}</b>
% выход план : <b>{plan_vyhod:.0f}%</b>
% выход факт: <b>{fact_vyhod:.0f}%</b>
КПП - <b>{kpp_count}/{int(fact_vyhod_count)}</b>
От 100 ЗВ - <b>{over_100_calls}/{int(fact_vyhod_count)}</b>
Продуктивные часы: <b>{prod_hours_str}</b>

Конва по ГП: <b>{gp_avg}</b>"""

    return admin_report

def render_dataframe_to_image(df_original, gp_avg=0.0, real_avg_usp=None, real_avg_dozvon=None, averages=None, report_title=""):
    df = df_original.copy()
    pct_cols = [c for c in ["% у рабочего места", "% дозвона до человека", "% успешных по дозвону"] if c in df.columns]
    numeric_cols = [c for c in ["Успешные", "Всего", "ЗП", "Категория"] if c in df.columns]

    for col in pct_cols:
        val = pd.to_numeric(df[col].astype(str).str.replace("%", "").str.replace(",", "."), errors="coerce")
        df[col] = df[col].apply(percent_value)
    for col in numeric_cols:
        df[col] = pd.to_numeric(df[col].astype(str).str.replace(",", "."), errors="coerce")

    avg_row = {col: "" for col in df.columns}
    avg_row["ФИО"] = "СРЕДНЕЕ"
    for col in pct_cols + numeric_cols:
        avg_row[col] = df[col].mean()

    if averages:
        avg_row.update({k:v for k,v in averages.items() if k in avg_row})
    if real_avg_usp is not None and "% успешных по дозвону" in avg_row:
        avg_row["% успешных по дозвону"] = real_avg_usp
    if real_avg_dozvon is not None and "% дозвона до человека" in avg_row:
        avg_row["% дозвона до человека"] = real_avg_dozvon

    if "% успешных по дозвону" in df.columns:
        df = df.sort_values(by="% успешных по дозвону", ascending=False).reset_index(drop=True)

    usp_avg_val = avg_row.get("% успешных по дозвону", 0.0)
    insert_idx = 0
    if "% успешных по дозвону" in df.columns:
        for idx_row, val in enumerate(df["% успешных по дозвону"]):
            if val < usp_avg_val:
                insert_idx = idx_row
                break
        else:
            insert_idx = len(df)

    df_above = df.iloc[:insert_idx]
    df_below = df.iloc[insert_idx:]
    df = pd.concat([df_above, pd.DataFrame([avg_row]), df_below], ignore_index=True)

    display_df = df.copy()
    display_df["ФИО"] = display_df["ФИО"].astype(str).str.replace(r"\s*\(.*?\)", "", regex=True).str.replace(r"\s+", " ", regex=True).str.strip()

    def fix_time_format(val):
        if pd.isnull(val):
            return ""
        v = str(val).strip()
        try:
            if v.startswith("1900-01-"):
                d_str, t_str = v.split(" ")
                days = int(d_str.split("-")[2])
                h, m, s = map(float, t_str.split(":"))
                return f"{days * 24 + int(h):02d}:{int(m):02d}:{int(s):02d}"
            elif "day" in v:
                parts = v.split(" ")
                days = int(parts[0])
                h, m, s = map(float, parts[-1].split(":"))
                return f"{days * 24 + int(h):02d}:{int(m):02d}:{int(s):02d}"
        except Exception:
            pass
        return v

    def safe_str(val):
        if pd.isnull(val):
            return ""
        v = str(val).strip()
        if v in ["NaT", "nan", "None", ""]:
            return ""
        if "1900-01-01" in v:
            v = v.replace("1900-01-01", "").strip()
        return v

    for col in pct_cols:
        display_df[col] = display_df[col].apply(lambda x: f"{x:.2f}%" if pd.notnull(x) and x != "" else "")
    for col in ["Успешные", "Всего", "ЗП"]:
        if col in display_df.columns:
            display_df[col] = display_df[col].apply(lambda x: f"{x:.0f}" if pd.notnull(x) and x != "" else "")
    if "Категория" in display_df.columns:
        display_df["Категория"] = display_df["Категория"].apply(lambda x: f"{x:.2f}" if pd.notnull(x) and x != "" else "")

    for col in df.columns:
        if col not in pct_cols and col not in numeric_cols and col != "ФИО":
            if col in ["Рабочее время", "Время перерывов"]:
                display_df[col] = display_df[col].apply(fix_time_format)
            else:
                display_df[col] = display_df[col].apply(safe_str)

    # Аккуратные переносы для длинных названий колонок в шапке
    header_map = {
        "Рабочее время": "Рабочее\nвремя",
        "Время перерывов": "Время\nперерывов",
        "% у рабочего места": "% у раб.\nместа",
        "% дозвона до человека": "% дозвона\nдо чел.",
        "% успешных по дозвону": "% усп. по\nдозвону",
        "Последнее действие": "Последнее\nдействие",
    }
    pretty_headers = [header_map.get(c, c) for c in display_df.columns]

    fig_w = 17
    fig_h = max(3.2, len(df) * 0.40 + 2.0)
    fig, ax = plt.subplots(figsize=(fig_w, fig_h))
    ax.axis("off")
    if report_title:
        ax.set_title(report_title + f"   |   Операторов: {len(df_original)}   |   ГП: {gp_avg:.2f}%", loc="left", fontsize=12, fontweight="bold", pad=15)

    cols_count = len(display_df.columns)
    col_widths = [0.32] + [0.68 / (cols_count - 1)] * (cols_count - 1)

    table = ax.table(
        cellText=display_df.values,
        colLabels=pretty_headers,
        loc="center",
        cellLoc="center",
        colWidths=col_widths,
    )
    table.auto_set_font_size(False)
    table.set_fontsize(8.5)
    table.scale(1.0, 1.85)

    rwg_cmap = mcolors.LinearSegmentedColormap.from_list("rwg", ["#f4cccc", "#ffffff", "#77c38d"])
    norm_dict = {}
    for col in pct_cols + [c for c in numeric_cols if c != "Категория"]:
        vals = pd.to_numeric(df[df["ФИО"] != "СРЕДНЕЕ"][col], errors="coerce").dropna()
        if not vals.empty:
            norm_dict[col] = mcolors.Normalize(vmin=vals.min(), vmax=vals.max())

    usp_col = "% успешных по дозвону"

    def get_usp_color(v):
        if gp_avg <= 0 or pd.isnull(v):
            return "#ffffff"
        t1, t2, t3, t4 = gp_avg * 0.70, gp_avg * 0.85, gp_avg * 1.15, gp_avg * 1.30
        if v < t1:
            return "#f4cccc"
        elif v < t2:
            return "#fce5cd"
        elif v < t3:
            return "#fff2cc"
        elif v < t4:
            return "#b7e1cd"
        else:
            return "#77c38d"

    for i, col in enumerate(df.columns):
        header_cell = table[(0, i)]
        header_cell.get_text().set_fontsize(8.0)
        header_cell.set_facecolor("#d9d2e9")
        header_cell.get_text().set_color("black")
        header_cell.get_text().set_weight("bold")
        header_cell.set_linewidth(0.5)
        header_cell.set_height(header_cell.get_height() * 1.35)

        for j in range(len(df)):
            is_avg_row = (df.iloc[j]["ФИО"] == "СРЕДНЕЕ")
            val = df.iloc[j][col]
            bg_color = "#ffffff"

            if is_avg_row:
                bg_color = "#d9d2e9"
                if col == usp_col:
                    bg_color = "#fff2cc"
            else:
                row_usp_val = pd.to_numeric(df.iloc[j].get(usp_col), errors="coerce")

                if col == "ФИО" or col == usp_col:
                    bg_color = get_usp_color(row_usp_val)
                elif col == "Рабочее время":
                    sec = parse_time_seconds_global(val)
                    bg_color = "#77c38d" if sec >= 4 * 3600 else "#f4cccc"
                elif col == "Время перерывов":
                    sec = parse_time_seconds_global(val)
                    bg_color = "#77c38d" if sec < 2 * 3600 else "#f4cccc"
                elif col == "Категория":
                    bg_color = "#ffffff"
                elif col in pct_cols + numeric_cols and col in norm_dict:
                    v_num = pd.to_numeric(val, errors="coerce")
                    if pd.notnull(v_num):
                        bg_color = mcolors.to_hex(rwg_cmap(norm_dict[col](v_num)))

            cell = table[(j + 1, i)]
            cell.set_facecolor(bg_color)
            cell.set_linewidth(0.5)

        if col == "ФИО":
            for j in range(len(df) + 1):
                cell_text = table[(j, i)].get_text()
                cell_text.set_horizontalalignment("left")

    max_dpi_by_sum = int(9000 / (fig_w + fig_h))
    optimal_dpi = max(30, min(200, max_dpi_by_sum))

    buf = io.BytesIO()
    plt.savefig(buf, format="png", bbox_inches="tight", pad_inches=0.05, dpi=optimal_dpi)
    buf.seek(0)
    plt.close()
    return buf

async def process_comparative_report(message: Message, df: pd.DataFrame, is_weekly: bool, *, focus_period=None, source=None, daily_targets=None, daily_project=None):
    df.columns = [str(c).strip() for c in df.columns]
    rename_dict = {}
    for col in df.columns:
        if "период" in col.lower() or "зп" in col.lower():
            rename_dict[col] = "ЗП"
    df.rename(columns=rename_dict, inplace=True)

    df = prepare_salary(df)
    df["Группа"] = group_numbers(df)
    df = df.dropna(subset=["Группа"]).copy()

    df["Рабочее_сек"] = df.get("Рабочее время", pd.Series(0, index=df.index)).apply(parse_time_seconds_global)
    df["Перерыв_сек"] = df.get("Время перерывов", pd.Series(0, index=df.index)).apply(parse_time_seconds_global)

    def clean_num(col_name):
        if col_name in df.columns:
            return pd.to_numeric(
                df[col_name].astype(str).str.replace(r"\s+", "", regex=True).str.replace(",", ".").str.replace("%", ""),
                errors="coerce",
            ).fillna(0)
        return pd.Series(0, index=df.index)

    df["Успешные_num"] = clean_num("Успешные")
    df["Всего_num"] = clean_num("Всего")
    df["Недозвон_num"] = clean_num("Недозвон")
    df["Некор_num"] = clean_num("Некоректные") if (focus_period or daily_targets is not None) else (clean_num("Некорректные") if "Некорректные" in df.columns else clean_num("Некор"))
    df["Смен_num"] = clean_num("Смен")
    df["ЗП_num"] = clean_num("ЗП")
    df["У_раб_места_num"] = clean_num("% у рабочего места")
    df["У_раб_места_num"] = df["% у рабочего места"].apply(percent_value)

    if not is_weekly and daily_targets is None:
        df["Смен_num"] = 1
    grouped = df.groupby("Группа").agg(
        Смен=("Смен_num", "sum"),
        ОБРАБОТАНО=("Всего_num", "sum"),
        УСПЕШНЫЕ=("Успешные_num", "sum"),
        Недозвон=("Недозвон_num", "sum"),
        Некор=("Некор_num", "sum"),
        Рабочее_сек=("Рабочее_сек", "sum"),
        Перерыв_сек=("Перерыв_сек", "sum"),
        ЗП=("ЗП_num", "sum"),
        У_раб_места=("У_раб_места_num", "mean"),
    ).reset_index()

    if (grouped["Смен"] <= 0).any():
        raise ValueError("В одной из групп отсутствуют смены")


    grouped["CR%"] = (grouped["УСПЕШНЫЕ"] / (grouped["ОБРАБОТАНО"] - grouped["Недозвон"] - grouped["Некор"]).where(lambda x: x > 0)) * 100
    grouped["ЗАЯВОК НА ОП"] = grouped["ОБРАБОТАНО"] / grouped["Смен"].replace(0, 1)
    grouped["УСПЕШЕК НА ОП"] = grouped["УСПЕШНЫЕ"] / grouped["Смен"].replace(0, 1)
    grouped["Продуктивное_сек_оп"] = grouped["Рабочее_сек"] / grouped["Смен"].replace(0, 1)
    grouped["Перерыв_сек_оп"] = grouped["Перерыв_сек"] / grouped["Смен"].replace(0, 1)
    grouped["% ДОЗВОНА"] = ((grouped["ОБРАБОТАНО"] - grouped["Недозвон"]) / grouped["ОБРАБОТАНО"].replace(0, 1)) * 100
    grouped["ОПЛАТА"] = grouped["ЗП"]
    grouped["ОПЛАТА НА ОП"] = grouped["ОПЛАТА"] / grouped["Смен"].replace(0, 1)

    final_df = pd.DataFrame()
    final_df["Группа"] = grouped["Группа"]
    final_df["CR%"] = grouped["CR%"].apply(lambda x: f"{x:.2f}%")
    final_df["Смен"] = grouped["Смен"].astype(int)
    final_df["Обрабо\n-тано"] = grouped["ОБРАБОТАНО"].astype(int)
    final_df["Заявок\nна ОП"] = grouped["ЗАЯВОК НА ОП"].apply(lambda x: f"{x:.2f}")
    final_df["Успеш\n-ные"] = grouped["УСПЕШНЫЕ"].astype(int)
    final_df["Успешек\nна ОП"] = grouped["УСПЕШЕК НА ОП"].apply(lambda x: f"{x:.2f}")
    final_df["Прод. время\nна ОП"] = grouped["Продуктивное_сек_оп"].apply(lambda s: format_seconds_global(s))
    final_df["Перерывы\nна ОП"] = grouped["Перерыв_сек_оп"].apply(lambda s: format_seconds_global(s))
    final_df["% у раб.\nместа"] = grouped["У_раб_места"].apply(lambda x: f"{x:.2f}%")
    final_df["% дозвона"] = grouped["% ДОЗВОНА"].apply(lambda x: f"{x:.2f}%")
    final_df["Оплата"] = grouped["ОПЛАТА"].apply(lambda x: f"{x:.2f}")
    final_df["Оплата\nна ОП"] = grouped["ОПЛАТА НА ОП"].apply(lambda x: f"{x:.2f}")

    total_smen = grouped["Смен"].sum()
    total_obrabotano = grouped["ОБРАБОТАНО"].sum()
    total_uspeshnye = grouped["УСПЕШНЫЕ"].sum()
    total_nedozvon = grouped["Недозвон"].sum()
    total_nekor = grouped["Некор"].sum()
    total_rabochee_sek = grouped["Рабочее_сек"].sum()
    total_pereryv_sek = grouped["Перерыв_сек"].sum()
    total_zp = grouped["ЗП"].sum()

    total_cr = (total_uspeshnye / (total_obrabotano - total_nedozvon - total_nekor) * 100) if (total_obrabotano - total_nedozvon - total_nekor) > 0 else 0
    total_zayavok_op = total_obrabotano / total_smen if total_smen > 0 else 0
    total_uspeshek_op = total_uspeshnye / total_smen if total_smen > 0 else 0
    total_prod_op = total_rabochee_sek / total_smen if total_smen > 0 else 0
    total_pereryv_op = total_pereryv_sek / total_smen if total_smen > 0 else 0
    total_rab_mesto = grouped["У_раб_места"].mean()
    total_dozvon = ((total_obrabotano - total_nedozvon) / total_obrabotano * 100) if total_obrabotano > 0 else 0
    total_oplata_op = total_zp / total_smen if total_smen > 0 else 0

    if focus_period and grouped["Группа"].eq("47").any() and grouped.loc[grouped["Группа"].eq("47"), "CR%"].notna().any():
        comparable = grouped.dropna(subset=["CR%"]).sort_values("CR%", ascending=False)
        target = comparable[comparable["Группа"].eq("47")]
        row = target.iloc[0]
        leader = comparable.iloc[0]
        start, deadline = focus_dates(source, focus_period)
        dates_text = f"в срок с {start:%d.%m} по {deadline:%d.%m}" if start else "в следующем периоде (даты в названии файла не найдены)"
        current = float(row["CR%"])
        leader_cr = float(leader["CR%"])
        goal_lo = max(math.ceil((current + .15 - 1e-8)*20)/20, math.ceil((leader_cr - 1e-8)*20)/20)
        goal_hi = goal_lo + .10
        work = float(row["Продуктивное_сек_оп"])
        place = float(row["У_раб_места"])
        pace = float(row["ЗАЯВОК НА ОП"])
        work_goal = max(work, total_prod_op)
        place_goal = max(place, total_rab_mesto)
        pace_goal = max(pace, total_zayavok_op)
        lead = (f"47 группа является лидером текущего среза с {fmt_pct_comma(current)}; задача — удержать лидерство"
                if str(leader["Группа"]) == "47" else f"с ориентиром на лидера среза — {leader['Группа']} группу с {fmt_pct_comma(leader_cr)}")
        text = (
            f"Необходимо повысить % конверсии по 47 группе с текущих {fmt_pct_comma(current)} до целевых "
            f"{fmt_pct_comma(goal_lo)}–{fmt_pct_comma(goal_hi)} ({lead}) {dates_text} за счёт:\n\n"
            f"• Увеличения обработки заявок (текущий объём — {fmt_int_space(row['ОБРАБОТАНО'])}, "
            f"успешных — {fmt_int_space(row['УСПЕШНЫЕ'])}). Темп обработки — с {pace:.2f} до не менее {math.ceil(pace_goal)} заявок на смену.\n"
            f"• {'Подтягивания' if work < total_prod_op or place < total_rab_mesto else 'Удержания'} продуктивных часов "
            f"(текущее значение — {format_seconds_global(work)}) и % у рабочего места ({fmt_pct_comma(place)}). "
            f"Средние значения по ГП — {format_seconds_global(total_prod_op)} и {fmt_pct_comma(total_rab_mesto)} соответственно. "
            f"Цели — не ниже {format_seconds_global(work_goal)} и {fmt_pct_comma(place_goal)}.\n\n"
            "Увеличить выработку времени и конверсию посредством:\n\n"
            "• Вывода сотрудников штата на полные смены до 8–9 часов в рамках согласованного графика.\n"
            "• Контроля в чате выходов в смену и завершения смены по формату: количество успешных / количество разговоров / продуктивные часы / % захода.\n"
            "• Работы с фокус-группой по разделению категорий:\n\n"
            "  • Категории 1–2 — увеличение продуктивного времени и темпа обработки заявок;\n"
            f"  • Категории 3–5 — фокус-группа на подтягивание конверсии в срок до {focus_deadline(source, focus_period)}."
        )
        focus_data.setdefault(message.chat.id, {})[(focus_period, "comp")] = (source, text)

    itogo_row = {
        "Группа": "ИТОГО",
        "CR%": f"{total_cr:.2f}%",
        "Смен": int(total_smen),
        "Обрабо\n-тано": int(total_obrabotano),
        "Заявок\nна ОП": f"{total_zayavok_op:.2f}",
        "Успеш\n-ные": int(total_uspeshnye),
        "Успешек\nна ОП": f"{total_uspeshek_op:.2f}",
        "Прод. время\nна ОП": format_seconds_global(total_prod_op),
        "Перерывы\nна ОП": format_seconds_global(total_pereryv_op),
        "% у раб.\nместа": f"{total_rab_mesto:.2f}%",
        "% дозвона": f"{total_dozvon:.2f}%",
        "Оплата": f"{total_zp:.2f}",
        "Оплата\nна ОП": f"{total_oplata_op:.2f}",
    }
    final_df = pd.concat([pd.DataFrame([itogo_row]), final_df], ignore_index=True)

    fig, ax = plt.subplots(figsize=(24, len(final_df) * 0.5 + 1.5))
    ax.axis("off")
    cols_count = len(final_df.columns)
    col_widths = [0.06] + [0.94 / (cols_count - 1)] * (cols_count - 1)

    table = ax.table(cellText=final_df.values, colLabels=final_df.columns, loc="center", cellLoc="center", colWidths=col_widths)
    table.auto_set_font_size(False)
    table.set_fontsize(12)
    table.scale(1.2, 2.4)

    rwg_cmap = mcolors.LinearSegmentedColormap.from_list("rwg", ["#f4cccc", "#ffffff", "#77c38d"])
    target_cols = {"CR%": "CR%", "Прод. время\nна ОП": "Продуктивное_сек_оп", "Оплата\nна ОП": "ОПЛАТА НА ОП"}
    norms = {}
    for final_col, raw_col in target_cols.items():
        vals = grouped[raw_col].dropna()
        if not vals.empty and vals.max() > vals.min():
            norms[final_col] = mcolors.Normalize(vmin=vals.min(), vmax=vals.max())
        else:
            norms[final_col] = None

    for i, col_name in enumerate(final_df.columns):
        table[(0, i)].set_facecolor("#6aa84f")
        table[(0, i)].get_text().set_color("white")
        table[(0, i)].get_text().set_weight("bold")
        table[(0, i)].get_text().set_fontsize(10)
        table[(1, i)].set_facecolor("#b6d7a8")
        table[(1, i)].get_text().set_weight("bold")
        for j in range(2, len(final_df) + 1):
            bg_color = "#ffffff"
            idx = j - 2
            if col_name in target_cols:
                raw_col = target_cols[col_name]
                val = grouped.iloc[idx][raw_col]
                if pd.notnull(val) and norms[col_name] is not None:
                    bg_color = mcolors.to_hex(rwg_cmap(norms[col_name](val)))
            table[(j, i)].set_facecolor(bg_color)

    target_dpi = 150 if len(final_df) > 30 else 230
    buf = io.BytesIO()
    plt.savefig(buf, format="jpeg", bbox_inches="tight", dpi=target_dpi)
    buf.seek(0)
    plt.close()
    image = buf.read()
    caption = f"Сравнение по ГП · {focus_period}" if focus_period else f"Сравнительный {'(Неделя)' if is_weekly else '(День)'}"
    if daily_targets is not None:
        caption = "Сравнительная по ГП " + str(daily_project)
        if len(grouped) < 2:
            caption += "\n⚠️ Выбрана только одна группа; сравнение с другими невозможно."
        for group in daily_targets:
            item = grouped[grouped["Группа"].eq(group)]
            if item.empty:
                continue
            lines = [f"{group} группа"]
            for field, label in (("CR%", "по конверсии"), ("Продуктивное_сек_оп", "по продуктивному")):
                valid = grouped[field].dropna()
                value = item.iloc[0][field]
                if pd.isna(value):
                    lines.append(f"Нет данных {label}")
                else:
                    place = 1 + int(valid.gt(value).sum())
                    lines.append(f"{place} из {len(valid)} {label}")
            caption += "\n\n" + "\n".join(lines)
    if focus_period:
        item = focus_data.get(message.chat.id, {}).get((focus_period, "comp"))
        if item:
            focus_data[message.chat.id][(focus_period, "comp")] = (item[0], item[1], image)
            caption += "\n\n" + item[1]
    await answer_report_card(message, image, caption, filename="comp.png")

focus_data = {}
rating_files = {}
KPI_ACTIONS = {
    "summary": "Сводка и диаграмма",
    "project": "Рейтинг ГП",
    "growth": "Зоны роста",
    "change": "Динамика",
    "operators": "Рейтинг операторов",
    "charts": "Диаграммы рейтинга",
    "staff": "Набор и увольнения",
    "upload": "Загрузить портянку",
    "operator": "Карточка оператора",
    "cp": "ЦП рейт",
}


def salary_period(name):
    dates = re.findall(r"(?<!\d)(\d{2})[._-](\d{2})[._-](\d{4})(?!\d)", name or "")
    if len(dates) < 2:
        return None
    try:
        pair = tuple(datetime(int(year), int(month), int(day)).date().isoformat() for day, month, year in dates[:2])
        return pair if pair[0] <= pair[1] else None
    except ValueError:
        return None


def remember_rating(user, frame, name):
    ranking = calculate_rating(frame)
    metrics = ["ID", "Смен", "Рабочее время", "Всего", "Успешные", "% дозвона до человека", "% успешных по дозвону", "За период"]
    ranking = ranking.merge(frame[metrics], on="ID", validate="one_to_one")
    if ranking.empty:
        raise ValueError("В Excel нет строк, подходящих для расчёта рейтинга.")
    period = salary_period(name)
    snapshots = rating_files.setdefault(user, {})
    snapshots[period or (name,)] = (name, ranking)
    if len(snapshots) > 8:
        del snapshots[next(iter(snapshots))]
    return ranking


def rating_chart(title, rows, highlight=None, suffix=""):
    if not rows:
        return None
    labels, values = zip(*rows)
    fig, axis = plt.subplots(figsize=(7, max(2.4, len(rows) * .45 + .85)))
    try:
        axis.barh(labels, values, color=["#14644d" if label == highlight else "#536579" for label in labels])
        axis.invert_yaxis()
        axis.set_title(title, loc="left", fontweight="bold")
        maximum = 100 if suffix == "%" else max(max(values), 1) * 1.18
        axis.set_xlim(0, maximum)
        axis.set_xticks([])
        axis.tick_params(axis="y", length=0, pad=8)
        for spine in axis.spines.values():
            spine.set_visible(False)
        for i, value in enumerate(values):
            label = (f"{value:.2f}".replace(".", ",") if suffix else str(value)) + suffix
            inside = value >= maximum * .14
            axis.text(value - maximum * .025 if inside else value + maximum * .025, i, label,
                      va="center", ha="right" if inside else "left",
                      color="white" if inside else "#1c2a38", fontweight="bold")
        fig.tight_layout()
        buf = io.BytesIO()
        fig.savefig(buf, format="png", dpi=150)
        return buf.getvalue()
    finally:
        plt.close(fig)


def focus_dates(source, period="Неделя"):
    dates = salary_period(source)
    if not dates:
        return None, None
    end = datetime.fromisoformat(dates[1]).date()
    if period == "Неделя":
        return end + timedelta(days=1), end + timedelta(days=7)
    first = (end.replace(day=28) + timedelta(days=4)).replace(day=1)
    last = (first.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
    return first, last


def focus_deadline(source, period="Неделя"):
    _, end = focus_dates(source, period)
    return end.strftime("%d.%m") if end else "конца следующего периода (дата файла не указана)"


def weekly_focus(frame, group, source=None, period="Неделя"):
    operators = frame.assign(cr=frame["% успешных по дозвону"].apply(percent_value),
                             shifts_num=frame["Смен"].apply(clean_num_val),
                             calls_num=frame["Всего"].apply(clean_num_val),
                             wins_num=frame["Успешные"].apply(clean_num_val),
                             work_num=frame["Рабочее время"].apply(parse_time_seconds_global))
    operators = operators[(operators.shifts_num > 0) & (operators.calls_num > 0) & operators.cr.notna()].copy()
    if operators.empty:
        return "Нет строк с достаточными данными для расчёта фокус-группы."
    operators = operators.sort_values(["cr", "calls_num"], ascending=[True, False])
    selected = operators.head(5)
    group_calls = frame["Всего"].map(clean_num_val).sum()
    reached = group_calls - frame["Недозвон"].map(clean_num_val).sum() - frame["Некоректные"].map(clean_num_val).sum()
    group_cr = frame["Успешные"].map(clean_num_val).sum() * 100 / reached if reached > 0 else float("nan")
    hours_ref = operators.work_num.sum() / operators.shifts_num.sum()
    deadline = focus_deadline(source, period)
    lines = [f"{len(selected)} сотрудников с самой низкой конверсией по дозвону при среднем показателе группы {fmt_pct_comma(group_cr)}. "
             "Объём и рабочее время указаны в среднем на смену по срезу.", ""]
    for _, row in selected.iterrows():
        lines.append(f"{clean_fio_string(row['ФИО'])} — {fmt_pct_comma(row.cr)}, "
                     f"{row.wins_num / row.shifts_num:.0f} успешных / {row.calls_num / row.shifts_num:.0f} обработанных, "
                     f"{format_seconds_global(row.work_num / row.shifts_num)}.")
    if len(operators) > len(selected):
        r = operators.iloc[len(selected)]
        lines.extend(["", f"Ближайшая зона риска — {clean_fio_string(r['ФИО'])}, {fmt_pct_comma(r.cr)}. Держу под своим контролем вместе с основной группой."])
    names = ", ".join(clean_fio_string(r["ФИО"]).split()[0] for _, r in selected.head(3).iterrows())
    low_hours = ", ".join(clean_fio_string(r["ФИО"]).split()[0] for _, r in selected.iterrows() if r.work_num / r.shifts_num < hours_ref)
    low_volume = [clean_fio_string(r["ФИО"]).split()[0] for _, r in selected.iterrows() if r.calls_num < 100]
    lo, hi = selected.cr.min(), selected.cr.max()
    goal_lo = max(3.0, math.ceil(hi * 10) / 10 + .1)
    goal_hi = max(goal_lo + .5, math.floor(group_cr * 10) / 10 if math.isfinite(group_cr) else goal_lo + .5)
    lines.extend(["", "Инструменты контроля и работы", "",
        "• Выставить каждому индивидуальный план по успешным с учётом его объёма разговоров. Контролировать выполнение в чате фокус-группы, просадки разбирать в ЛС в ту же смену.",
        "• Публиковать общий срез в рабочем чате, а в чате фокус-группы отмечать сотрудников тегами и давать каждому конкретную задачу на следующую смену.",
        "• Ежедневно показывать динамику по дню в разрезе ГП и отмечать тех, кто прибавил.",
        f"• Проводить от 6 параллелек в день. В первую очередь — {names}. Разобрать качество отработки клиентов, возражения и дожимы."
        + (f" Дополнительно контролировать продуктивное время и статусы: {low_hours}." if low_hours else ""),
        *(["• Малый объём за период: " + ", ".join(low_volume) + ". Сначала набрать достаточное число разговоров, затем оценивать устойчивость конверсии."] if low_volume else []),
        "", f"🔮 Цели до {deadline}:", "",
        f"1) Поднять конверсию участников с текущего диапазона {fmt_pct_comma(lo)}–{fmt_pct_comma(hi)} до {fmt_pct_comma(goal_lo)}–{fmt_pct_comma(goal_hi)}.",
        f"2) Вывести из критической зоны минимум {min(3, len(selected))} из {len(selected)} операторов. Для выхода из фокус-группы ориентир — от {fmt_pct_comma(goal_lo)} по дозвону в следующем срезе."])
    return "\n\n".join(lines[:1]) + "\n" + "\n".join(lines[1:])


def rating_focus(frame, period, source, plan_source=None):
    ranking = calculate_rating(frame)
    rows = ranking[ranking["Группа"].eq("47")].copy()
    if rows.empty:
        raise ValueError("В рейтинге нет операторов 47 группы.")
    rows["До перехода"] = rows["До перехода"].map(lambda v: float(v) if pd.notna(v) else float("nan"))
    current = counts(ranking, "47")
    deadline = focus_deadline(plan_source or source, period)
    lines = []
    moved_into_top = 0
    selected_ids = set()
    methods = {
        2: "контроль качества отработки клиентов, параллельки и дожимы",
        3: "увеличение продуктивного времени, контроль статусов и темпа обработки заявок",
        4: "контроль выхода в смену, разбор возражений и отработку дожимов",
    }
    for cat, limit in ((2, 4), (3, 4), (4, 3)):
        candidates = rows[rows["Категория"].eq(cat)].dropna(subset=["До перехода"]).sort_values("До перехода").head(limit)
        if candidates.empty:
            continue
        lines.append(f"В {cat-1}-ю категорию вывести {len(candidates)} сотрудников из {cat}-й через {methods[cat]}:")
        for i, (_, r) in enumerate(candidates.iterrows(), 1):
            lines.append(f"{i}) {clean_fio_string(r['ФИО'])} — {money(r['До перехода'])}")
            selected_ids.add(r["ID"])
        if cat == 4:
            moved_into_top = len(candidates)
        lines.append("")
    metrics = frame.set_index("ID") if "ID" in frame and not frame["ID"].duplicated().any() else None
    risk = rows[rows["Категория"].isin([4,5]) & ~rows["ID"].isin(selected_ids)].copy()
    if metrics is not None:
        risk["cr"] = risk["ID"].map(metrics["% успешных по дозвону"].apply(percent_value))
        risk["calls"] = risk["ID"].map(metrics["Всего"].apply(clean_num_val))
        risk = risk.sort_values(["Категория","cr"], ascending=[False,True], na_position="last")
    else:
        risk = risk.sort_values(["Категория","До перехода"], ascending=[False,True])
    if not risk.empty:
        lines.append("⚠️ На индивидуальном контроле по 4–5-й категориям")
        for i, (_, r) in enumerate(risk.head(3).iterrows(), 1):
            cr = r.get("cr", float("nan"))
            calls = r.get("calls", float("nan"))
            detail = f", конверсия {fmt_pct_comma(cr)}" if pd.notna(cr) else ""
            task = (f"Обработано {calls:.0f} за период: сначала набираем объём для оценки конверсии." if pd.notna(calls) and calls < 100
                    else "Приоритет — параллельки, разбор потерянных успешных, контроль продуктивных часов и качества отработки.")
            lines.append(f"{i}) {clean_fio_string(r['ФИО'])} — {r['Категория']}-я категория, {money(r['До перехода'])}{detail}. {task}")
        lines.append("")
    lines.extend([f"🔮 Прогноз до {deadline} при выполнении переводов", "", "Итого в 1–3-й категориях:",
                  f"Сейчас: {sum(current[:3])}", f"Планирую: {sum(current[:3])+moved_into_top}"])
    shown = rows.sort_values(["Категория","Место"])
    fig, ax = plt.subplots(figsize=(11, max(3, len(shown)*.30+1)))
    try:
        ax.axis("off")
        table = ax.table(cellText=[[clean_fio_string(r["ФИО"]), money(r["До перехода"]) if pd.notna(r["До перехода"]) else "0 ₽", str(r["Категория"])] for _,r in shown.iterrows()],
                         colLabels=["ФИО","До перехода","Категория"], cellLoc="left", loc="center", colWidths=[.68,.17,.15])
        table.auto_set_font_size(False);table.set_fontsize(9);table.scale(1,1.3)
        for i,(_,r) in enumerate(shown.iterrows(),1):
            table[(i,2)].set_facecolor("#d8e6bf" if r["Категория"]<=3 else "#e8b6b6")
        for j in range(3):table[(0,j)].set_facecolor("#d8d1e6")
        buf=io.BytesIO();fig.savefig(buf,format="png",bbox_inches="tight",dpi=150)
        return buf.getvalue(), "\n".join(lines)
    finally:
        plt.close(fig)


async def send_rating_summary(message, ranking, source):
    report = f"{source}\n\n{summary(ranking, '47')}"
    categories = counts(ranking, "47")
    if not sum(categories):
        await message.answer(report)
        return
    chart = rating_chart("47 группа · категории", [
        (f"Категория {number}", count) for number, count in enumerate(categories, 1)
    ])
    await answer_report_card(message, chart, report, filename="rating-categories.png")


@dp.message(F.text == "Рейтинг 8 кластер")
async def open_kpi(message: Message, state: FSMContext):
    await state.clear()
    await state.set_state(ReportFSM.waiting_for_rating_file)
    buttons = [InlineKeyboardButton(text=label, callback_data=f"kpi:{key}") for key, label in KPI_ACTIONS.items()]
    await message.answer("Рейтинг 8 кластер · 47 группа\nПришли месячный Excel, чтобы сразу получить сводку и диаграмму, или выбери отчёт ниже.", reply_markup=InlineKeyboardMarkup(
        inline_keyboard=[buttons[i:i + 2] for i in range(0, len(buttons), 2)]
    ))


@dp.message(ReportFSM.waiting_for_rating_file, F.document)
async def upload_rating(message: Message, state: FSMContext):
    try:
        file = await bot.download(message.document)
        name = message.document.file_name or "Выгрузка KPI"
        ranking = remember_rating(message.chat.id, prepare_salary(pd.read_excel(file)), name)
    except (ValueError, OSError, BadZipFile, TelegramAPIError) as exc:
        await message.answer(f"Ошибка Excel. {exc}")
        return
    if (await state.get_data()).get("rating_view") == "operators":
        await send_operator_rating(message, ranking, name, "47")
    else:
        await send_rating_summary(message, ranking, name)
    await state.clear()


@dp.message(ReportFSM.waiting_for_staff_plan, F.text)
async def save_staff_plan(message: Message, state: FSMContext):
    parts = message.text.split(maxsplit=4)
    if len(parts) < 4 or any(not item.isdecimal() for item in parts[:4]):
        await message.answer("Введи четыре числа: штат на начало, уволено, ещё план, набор.")
        return
    size, dismissed, planned, hires = map(int, parts[:4])
    total = dismissed + planned
    remaining = size - total + hires
    if not size or total > size or not remaining:
        await message.answer("Проверь штат и количество увольнений. Для процентов обе базы должны быть больше нуля.")
        return
    reason = f"\nПричина плана: {parts[4]}" if len(parts) == 5 else ""
    plan = (f"Уволено {dismissed} из {size} ({fmt_pct_comma(dismissed / size * 100)}). "
            f"Ещё в плане {planned}, набор {hires}.\n"
            f"Итого {total} увольнений, {fmt_pct_comma(total / size * 100)} от исходного штата "
            f"или {fmt_pct_comma(total / remaining * 100)} от прогнозного штата ({remaining} человек).{reason}")
    period = (await state.get_data()).get("staff_period", "Неделя")
    focus_data.setdefault(message.chat.id, {})[(period, "staff")] = (None, plan)
    await state.clear()
    await message.answer(plan)


@dp.callback_query(F.data.startswith("kpi:"))
async def show_kpi(call: CallbackQuery, state: FSMContext):
    await call.answer()
    action = call.data.split(":", 1)[1]
    chat = call.message.chat.id
    await state.clear()
    if action == "upload":
        await state.set_state(ReportFSM.waiting_for_rating_file)
        await call.message.answer("Пришли Excel с 1-го числа месяца по дату среза. Для сравнения загрузи и предыдущий срез отдельным файлом.")
        return
    if action == "operator":
        if not rating_files.get(chat):
            await call.message.answer("Сначала загрузи месячный Excel.")
            return
        await state.set_state(ReportFSM.waiting_for_operator)
        await call.message.answer("Введи фамилию или ID оператора 47-й группы.")
        return
    if action == "cp":
        if not rating_files.get(chat):
            await call.message.answer("Сначала загрузи текущий и предыдущий срезы KPI.")
            return
        await state.set_state(ReportFSM.waiting_for_cp)
        await call.message.answer("Напиши цели, по одной строке на оператора: ID и сумма в рублях. Затем загрузи Excel за период ЦП.")
        return
    if action == "staff":
        await state.set_state(ReportFSM.waiting_for_staff_plan)
        await call.message.answer("Введи штат на начало, уволено, ещё план, набор и при желании причину. Например: 42 1 1 10 Перестал выходить на связь")
        return

    snapshots = rating_files.get(chat, {})
    dated = sorted((key for key in snapshots if len(key) == 2), key=lambda key: key[1])
    latest = dated[-1] if dated else next(reversed(snapshots), None)
    if latest is None:
        await state.set_state(ReportFSM.waiting_for_rating_file)
        await state.update_data(rating_view=action)
        if action == "operators":
            await call.message.answer("Пришли месячный Excel. Бот покажет операторов по категориям.")
        else:
            await call.message.answer("Пришли месячный Excel. Бот сразу покажет сводку и диаграмму.")
        return
    name, ranking = snapshots[latest]
    group = "47"
    report = f"{name}\n\n{summary(ranking, group)}"
    chart = None
    if action == "summary":
        await send_rating_summary(call.message, ranking, name)
        return
    elif action == "growth":
        report = f"{name}\n\n{growth(ranking, group)}"
    elif action == "project":
        gp = "Солянка прочее"
        project = ranking[ranking["ГП"].eq(gp)]
        lines = [name, f"Рейтинг ГП · {gp}"]
        lines += [f"{place}. {clean_fio_string(name)} · гр. {number} · кат. {category} · {money(income)}"
                  for place, name, number, category, income in project[["Место", "ФИО", "Группа", "Категория", "Доход УСП"]].itertuples(index=False, name=None)]
        report = "\n".join(lines)
    elif action == "change":
        if len(dated) < 2:
            await call.message.answer("Для динамики нужны два Excel с разными периодами в названии.")
            return
        before_name, before = snapshots[dated[-2]]
        old, new = counts(before, group), counts(ranking, group)
        moves = before[before["Группа"].eq(group)][["ID", "Категория"]].merge(
            ranking[ranking["Группа"].eq(group)][["ID", "Категория"]], on="ID", suffixes=("_до", "_после")
        )
        report += f"\n\nБаза сравнения · {before_name}\n"
        report += "\n".join(f"Категория {i}  {a} → {b} ({b-a:+})" for i, (a, b) in enumerate(zip(old, new), 1))
        report += f"\nУлучшили категорию: {(moves['Категория_после'] < moves['Категория_до']).sum()}"
        report += f"\nСнизили категорию: {(moves['Категория_после'] > moves['Категория_до']).sum()}"
    elif action == "operators":
        await send_operator_rating(call.message, ranking, name, group)
        return
    elif action == "charts":
        groups = ("17", "31", "47", "29")
        shares = []
        premiums = []
        for number in groups:
            categories = counts(ranking, number)
            if sum(categories):
                shares.append((f"{number} группа", sum(categories[:3]) / sum(categories) * 100))
                premiums.append((f"{number} группа", sum(n * rate for n, rate in zip(categories, (2000, 1300, 600, 0, 0)))))
        for title, values, suffix in (("Доля ТОП‑1–3", shares, "%"), ("Премия СВ, ₽", premiums, "")):
            image = rating_chart(title, values, "47 группа", suffix)
            if image:
                await call.message.answer_photo(BufferedInputFile(image, filename="rating-chart.png"))
        return
    if chart:
        await answer_report_card(call.message, chart, report, filename="kpi.png")
    else:
        for chunk in split_text(report):
            await call.message.answer(chunk)


def ordered_ratings(chat):
    snapshots = rating_files.get(chat, {})
    dated = sorted((key for key in snapshots if len(key) == 2), key=lambda key: key[1])
    return [snapshots[key] for key in dated] or list(snapshots.values())


@dp.message(ReportFSM.waiting_for_operator, F.text)
async def show_operator(message: Message, state: FSMContext):
    source, ranking = ordered_ratings(message.chat.id)[-1]
    query = message.text.strip().casefold()
    rows = ranking[ranking["Группа"].eq("47")]
    if query.isdecimal():
        rows = rows[rows["ID"].astype(str).eq(query)]
    else:
        rows = rows[rows["ФИО"].map(clean_fio_string).str.casefold().str.startswith(query)]
    if not query or len(rows) != 1:
        names = "\n".join(f"{r['ID']} · {clean_fio_string(r['ФИО'])}" for _, r in rows.head(10).iterrows())
        await message.answer(f"Уточни ID оператора.\n{names}" if names else "Оператор не найден. Проверь фамилию или ID.")
        return
    row = rows.iloc[0]
    peers = ranking[ranking["Группа"].eq("47")]
    direction = ranking[ranking["ГП"].eq(row["ГП"])]
    hits = (direction["Всего"].map(clean_num_val) * direction["% дозвона до человека"].map(percent_value) / 100).round().sum()
    goal = direction["Успешные"].map(clean_num_val).sum() * 100 / hits if hits else float("nan")
    card = operator_card(row, operator_benchmarks(peers), goal)
    gap = money(row["До перехода"]) if pd.notna(row["До перехода"]) else "верхняя категория"
    await message.answer(f"{card}\nКатегория {row['Категория']} · место {row['Место']} в ГП · до перехода: {gap}"
                         f"\n{html.escape(str(source))}", parse_mode="HTML")
    await state.clear()


@dp.message(ReportFSM.waiting_for_cp, F.text)
async def set_cp_targets(message: Message, state: FSMContext):
    goals = {}
    for line in message.text.strip().splitlines():
        match = re.fullmatch(r"(\d+)\s+(\d+(?:[.,]\d{1,2})?)", line.strip())
        if not match or match[1] in goals:
            await message.answer("Каждая строка должна содержать уникальный ID и цель, например 12345 8000.")
            return
        goals[match[1]] = float(match[2].replace(",", "."))
    if not goals:
        await message.answer("Добавь хотя бы одного оператора.")
        return
    await state.update_data(cp_goals=goals)
    await state.set_state(ReportFSM.waiting_for_cp_file)
    await message.answer("Пришли Excel за период ЦП. Для категории «после» возьму последний месячный рейтинг.")


@dp.message(ReportFSM.waiting_for_cp_file, F.document)
async def report_cp(message: Message, state: FSMContext):
    try:
        file = await bot.download(message.document)
        data = prepare_salary(pd.read_excel(file))
        if not {"ID", "За период"} <= set(data.columns):
            raise ValueError("Нужны столбцы ID и За период.")
    except (ValueError, OSError, BadZipFile, TelegramAPIError) as exc:
        await message.answer(f"Ошибка Excel. {exc}")
        return
    goals = (await state.get_data())["cp_goals"]
    snapshots = ordered_ratings(message.chat.id)
    current_name, current = snapshots[-1]
    previous_name, previous = snapshots[-2] if len(snapshots) > 1 else ("нет среза", current.iloc[:0])
    current = current.set_index(current["ID"].astype(str))
    previous = previous.set_index(previous["ID"].astype(str))
    data = data.set_index(data["ID"].astype(str))
    lines = [f"ЦП рейт · {message.document.file_name}", f"Рейтинг до · {previous_name}", f"Рейтинг после · {current_name}"]
    for operator, goal in goals.items():
        if operator not in data.index:
            lines.append(f"\nID {operator} · в выгрузке ЦП нет данных")
            continue
        row = data.loc[operator]
        old = previous.loc[operator] if operator in previous.index else None
        new = current.loc[operator] if operator in current.index else None
        category_before = old["Категория"] if old is not None else "—"
        category_after = new["Категория"] if new is not None else "—"
        group = CONFIG["groups"].get(str(group_numbers(pd.DataFrame([row])).iloc[0]))
        fact = clean_num_val(row["За период"]) - clean_num_val(row["Всего"]) * CONFIG["prices"][group] if group else None
        status = "нет тарифа ГП" if fact is None else ("цель выполнена" if fact > goal else "цель не выполнена")
        lines.append(f"\n{clean_fio_string(row['ФИО'])} · категория {category_before} → {category_after}")
        lines.append(f"Доход УСП: {money(fact) if fact is not None else '—'} / {money(goal)} · {status}")
        shifts = clean_num_val(row["Смен"])
        old_shifts = clean_num_val(old["Смен"]) if old is not None else 0
        if shifts > 0 and old_shifts > 0:
            old_hours = format_seconds_global(parse_time_seconds_global(old["Рабочее время"]) / old_shifts)
            new_hours = format_seconds_global(parse_time_seconds_global(row["Рабочее время"]) / shifts)
            lines.append(f"На смену: время {old_hours} → {new_hours}, "
                         f"звонки {clean_num_val(old['Всего']) / old_shifts:.0f} → {clean_num_val(row['Всего']) / shifts:.0f}, "
                         f"доход {money(clean_num_val(old['За период']) / old_shifts)} → {money(clean_num_val(row['За период']) / shifts)}.")
            lines.append(f"Конверсия: {fmt_pct_comma(percent_value(old['% успешных по дозвону']))} → "
                         f"{fmt_pct_comma(percent_value(row['% успешных по дозвону']))}.")
    for chunk in split_text("\n".join(lines)):
        await message.answer(chunk)
    await state.clear()



async def send_operator_rating(message, ranking, source, group):
    rows = ranking.loc[ranking["Группа"].eq(group)].sort_values(["Категория", "Место"])
    if rows.empty:
        await message.answer(f"В выгрузке нет операторов группы {group}.")
        return

    await message.answer(
        f"<b>Рейтинг операторов · группа {group}</b>\n{html.escape(str(source))}\n\n"
        "Сумма до перехода рассчитана по доходу УСП. "
        "Ориентиры для фокуса взяты из категории на ступень выше по тому же ГП.",
        parse_mode="HTML",
    )
    cohorts = {}
    for category, operators in rows.groupby("Категория", sort=False):
        cards = [f"<b>{category} категория · {len(operators)} чел.</b>"]
        for _, row in operators.iterrows():
            if category == 1:
                cards.append(operator_card(row, {}, float("nan"), include_focus=False))
                continue

            key = row["ГП"], category - 1
            if key not in cohorts:
                peers = ranking.loc[ranking["ГП"].eq(key[0]) & ranking["Категория"].eq(key[1])]
                contacts = count_human_contacts(peers)
                goal = peers["Успешные"].map(clean_num_val).sum() * 100 / contacts if contacts else float("nan")
                cohorts[key] = operator_benchmarks(peers), goal

            gap = f"{row['До перехода']:,.2f}".replace(",", " ").replace(".", ",")
            card = operator_card(row, *cohorts[key])
            metrics, focus = card.rsplit("\n", 1)
            cards.append(f"{metrics}\nДо {category - 1}-й категории — <b>{gap} ₽</b>.\n{focus}")

        for chunk in split_text("\n\n".join(cards)):
            await message.answer(chunk, parse_mode="HTML")


def focus_menu(period):
    week = period == "Неделя"
    suffix = "неделя" if week else "месяц"
    labels = {
        "rating": "Рейтинг операторов (КПАЙ)",
        "slice": "Срез за неделю" if week else "Срез за месяц",
        "comp": f"Сравнение по ГП {suffix}",
        "zakhod": f"% захода {suffix}",
        "collect": "Собрать фокусировку",
        "staff": "Набор и увольнения",
    }
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=label, callback_data=f"focus:{'w' if week else 'm'}:{kind}")]
        for kind, label in labels.items()
    ])


@dp.message(F.text.in_({"Фокусировка", "Результаты за месяц"}))
async def open_focus(message: Message, state: FSMContext):
    await state.clear()
    month = message.text == "Результаты за месяц"
    if month:
        await state.set_state(ReportFSM.waiting_for_focus_file)
        await state.update_data(focus_kind="slice", focus_period="Месяц")
    await message.answer("Результаты за месяц · пришли Excel для среза или выбери отчёт ниже." if month else "Фокусировка · неделя",
                         reply_markup=focus_menu("Месяц" if month else "Неделя"))


@dp.callback_query(F.data.regexp(r"^focus:[wm]:(rating|slice|comp|zakhod|collect|staff)$"))
async def choose_focus(call: CallbackQuery, state: FSMContext):
    await call.answer()
    await state.clear()
    _, code, kind = call.data.split(":")
    period = "Неделя" if code == "w" else "Месяц"
    if kind == "staff":
        await state.set_state(ReportFSM.waiting_for_staff_plan)
        await state.update_data(staff_period=period)
        await call.message.answer("Введи штат на начало, уволено, ещё план, набор и причину. Например: 42 1 1 10 Перестал выходить на связь")
        return
    if kind == "collect":
        data = focus_data.get(call.message.chat.id, {})
        sections = [(key, data[(period,key)]) for key in ("rating","slice","comp","zakhod","staff") if (period,key) in data]
        if not sections:
            await call.message.answer("Сначала загрузи выгрузки из этого меню.")
            return
        # A weekly salary file is the authoritative planning date; reject conflicting weekly periods.
        dates = {salary_period(data[(period,k)][0]) for k in ("slice","comp") if (period,k) in data and salary_period(data[(period,k)][0])}
        if len(dates)>1:
            await call.message.answer("Периоды недельного среза и сравнения по ГП различаются. Загрузи оба за одну неделю.")
            return
        plan_source = next((data[(period,k)][0] for k in ("slice","comp") if (period,k) in data and salary_period(data[(period,k)][0])), None)
        missing=[label for k,label in (("rating","рейтинг КПАЙ"),("slice","недельный срез"),("comp","сравнение по ГП"),("zakhod","заходы")) if (period,k) not in data]
        if missing:await call.message.answer("Не загружено: "+", ".join(missing)+". Отправляю готовые разделы отдельно.")
        for key,item in sections:
            source,text=item[:2]
            image=item[2] if len(item)>2 else None
            if key=="rating" and len(item)>3:
                image,text=rating_focus(item[3],period,source,plan_source)
            if key=="zakhod":
                text += f"\n\n🔮 Цели до {focus_deadline(plan_source or source, period)}: удерживать общий показатель не ниже 80%, индивидуально вывести операторов ниже 75% к 80% и закрепить результат повторной проверкой звонков."
            if image:
                await answer_report_card(call.message, image, text, filename=f"focus-{key}.png")
            else:
                for chunk in split_text(text):
                    await call.message.answer(chunk)
        return
    await state.set_state(ReportFSM.waiting_for_focus_file)
    await state.update_data(focus_kind=kind, focus_period=period)
    await call.message.answer(f"{period} · пришли Excel {'по заходам' if kind == 'zakhod' else 'с выгрузкой зарплат'} за нужный период.")


def slice_image(frame, period, source):
    group = select_group(frame, "47").rename(columns={"За период": "ЗП", "Категория 1-4": "Категория"})
    shifts = group["Смен"].apply(clean_num_val)
    group = group[shifts.gt(0)].copy()
    shifts = shifts.loc[group.index]
    if group.empty:
        raise ValueError("В файле нет операторов 47-й группы с отработанными сменами.")
    averages = group_averages(group.assign(Смен=shifts), True)
    calls = group["Всего"].apply(clean_num_val).sum()
    wins = group["Успешные"].apply(clean_num_val).sum()
    missed = group["Недозвон"].apply(clean_num_val).sum()
    reached = calls - missed - group["Некоректные"].apply(clean_num_val).sum()
    cr = wins / reached * 100 if reached > 0 else None
    gp = frame[group_numbers(frame).map(CONFIG["groups"]).eq(CONFIG["groups"]["47"])]
    gp_calls = gp["Всего"].apply(clean_num_val).sum() - gp["Недозвон"].apply(clean_num_val).sum() - gp["Некоректные"].apply(clean_num_val).sum()
    gp_cr = gp["Успешные"].apply(clean_num_val).sum() / gp_calls * 100 if gp_calls > 0 else 0
    shown = group.copy()
    shown["ФИО"] = shown["ФИО"].map(clean_fio_string)
    for col in ("Рабочее время", "Время перерывов"):
        shown[col] = (group[col].apply(parse_time_seconds_global) / shifts).map(format_seconds_global)
    for col in ("Успешные", "Всего", "ЗП"):
        if col in shown:
            shown[col] = group[col].apply(clean_num_val) / shifts
    columns = ["ФИО", "Рабочее время", "Время перерывов", "% у рабочего места", "% дозвона до человека",
               "% успешных по дозвону", "Успешные", "Всего", "Категория", "ЗП"]
    image = render_dataframe_to_image(
        shown[[col for col in columns if col in shown]], gp_cr, cr,
        (calls - missed) / calls * 100 if calls else None, averages,
        f"Группа 47 | {period} · на смену | Операторов: {len(group)} | ГП: {fmt_pct_comma(gp_cr)}",
    )
    text = weekly_focus(group, "47", source, period)
    return image.getvalue(), text


def focus_zakhod(frame, period, source):
    groups, operators, name_column = generate_zakhod_report_text(frame, "47", focus=True)
    groups = [group for group in groups if group["group_num"].isdecimal() and group["eval_calls"] > 0]
    target = next((item for item in groups if item["group_num"] == "47"), None)
    if target is None:
        raise ValueError("В файле нет оценённых звонков 47-й группы.")
    chart_groups = groups[:20]
    if target not in chart_groups:
        chart_groups = [*chart_groups[:19], target]
    graph = rating_chart(f"Заходы по группам · {period.lower()}", [
        (f"{group['group_num']} группа", group["pct"]) for group in chart_groups
    ], "47 группа", "%")
    text = [f"{period} · {source}", f"47 группа · {groups.index(target) + 1}-е место из {len(groups)} · "
            f"{fmt_pct_comma(target['pct'])} ({fmt_int_space(target['zakhod'])} из {fmt_int_space(target['eval_calls'])} оц.)",
            f"До лидера {max(0, groups[0]['pct'] - target['pct']):.2f} п. п. · до цели 80% {max(0, 80 - target['pct']):.2f} п. п."]
    priority = operators[operators["op_pct"].lt(80)].head(10)
    if not priority.empty and name_column:
        text.append("\nКого подтянуть в первую очередь")
        for place, (_, row) in enumerate(priority.iterrows(), 1):
            text.append(f"{place}. {clean_fio_string(row[name_column])} · {fmt_pct_comma(row['op_pct'])} "
                        f"({fmt_int_space(row['zakhod_num'])} из {fmt_int_space(row['evaluated'])} оц.)")
    text.append("\nПлан: взять примеры начала звонка у групп с заходом выше 85%, закрепить операторов за наставниками. "
                "При просадке наставник слушает свежие звонки, даёт конкретную фразу с оффером и мягкой альтернативой "
                "и перепроверяет следующие звонки в ту же смену.")
    return graph, "\n".join(text)


@dp.message(ReportFSM.waiting_for_focus_file, F.document)
async def upload_focus(message: Message, state: FSMContext):
    setup = await state.get_data()
    period, kind = setup["focus_period"], setup["focus_kind"]
    source = message.document.file_name or "Excel"
    dates = salary_period(source)
    if period == "Месяц" and kind != "rating" and dates and (not dates[0].endswith("-01") or dates[0][:7] != dates[1][:7]):
        await message.answer("Для месячного отчёта нужен Excel с 1-го числа по дату среза в том же месяце.")
        return
    try:
        file = await bot.download(message.document)
        frame = pd.read_excel(file)
        if kind not in ("zakhod", "rating"):
            frame = prepare_salary(frame)
        if kind == "comp":
            if select_group(frame, "47").empty:
                raise ValueError("В выгрузке нет операторов 47-й группы.")
            await process_comparative_report(message, frame.copy(), True, focus_period=period, source=source)
            if period == "Месяц" and salary_period(source) and salary_period(source)[0].endswith("-01"):
                try:
                    remember_rating(message.chat.id, frame, source)
                except ValueError:
                    pass
        else:
            if kind == "rating":
                plan_source = next((focus_data.get(message.chat.id, {}).get((period,k),(None,))[0] for k in ("slice","comp") if salary_period(focus_data.get(message.chat.id, {}).get((period,k),(None,))[0])), None)
                image, text = rating_focus(frame, period, source, plan_source)
            else:
                image, text = (focus_zakhod if kind == "zakhod" else slice_image)(frame, period, source)
            await answer_report_card(message, image, text, filename=f"{kind}.png")
            focus_data.setdefault(message.chat.id, {})[(period, kind)] = (source, text, image, frame if kind == "rating" else None)
            if period == "Месяц" and kind == "slice":
                try:
                    ranking = remember_rating(message.chat.id, frame, source)
                except (ValueError, KeyError) as exc:
                    await message.answer(f"Срез готов. Для сводки KPI нужна выгрузка из «Портянки». {exc}")
                else:
                    await send_rating_summary(message, ranking, source)
    except (ValueError, KeyError, OSError, BadZipFile, TelegramAPIError) as exc:
        await message.answer(f"Ошибка Excel. {exc}\nПришли исправленный файл.")
        return
    await state.clear()




# ==================== ОТЧЁТ ЗА КЛАСТЕР ====================
CLUSTER_PLAN_RATE = 0.45


def cluster_totals(frame):
    """Сводка дневной выгрузки по всем операторам загруженного кластера."""
    frame = frame.copy()
    frame.columns = frame.columns.astype(str).str.strip()
    required = {"ID", "ФИО", "Смен", "Всего", "Рабочее время",
                "Время в звонках", "Время ожидания заявки"}
    missing = required - set(frame.columns)
    if missing:
        raise ValueError("Не хватает столбцов: " + ", ".join(sorted(missing)))
    ids = pd.to_numeric(frame["ID"], errors="coerce")
    named = frame["ФИО"].notna() & frame["ФИО"].astype(str).str.strip().ne("")
    operators = frame.loc[ids.notna() & ids.gt(0) & named &
                          ~frame["ФИО"].astype(str).str.match(r"^\s*(итого|среднее|всего)\b", case=False)].copy()
    if operators.empty:
        raise ValueError("В файле нет строк с операторами.")
    if ids.loc[operators.index].duplicated().any():
        raise ValueError("В выгрузке повторяются ID. Нужен один дневной срез.")
    def numbers(column):
        values = pd.to_numeric(operators[column].astype(str)
                               .str.replace(r"[\s\u00a0]", "", regex=True)
                               .str.replace(",", ".", regex=False), errors="coerce")
        if values.isna().any() or any(not math.isfinite(x) or x < 0 or x % 1 for x in values):
            raise ValueError(f"Некорректные данные в столбце «{column}».")
        return values
    shifts = numbers("Смен")
    requests = numbers("Всего")
    if shifts.gt(1).any():
        raise ValueError("Нужна выгрузка за один день, а не за неделю или месяц.")
    active = shifts.gt(0)
    if not active.any():
        raise ValueError("В выгрузке нет отработанных смен.")
    if requests.loc[~active].gt(0).any():
        raise ValueError("Есть обработанные заявки у оператора без смены. Проверьте выгрузку.")
    count = int(shifts.sum())
    total = int(requests.loc[active].sum())
    def duration(col):
        def seconds(value):
            if pd.isna(value):
                raise ValueError(f"Пустое время в столбце «{col}».")
            if isinstance(value, (int, float)):
                result = float(value) * 86400
            else:
                result = parse_time_seconds_global(value)
            if not math.isfinite(result) or result < 0:
                raise ValueError(f"Некорректное время в столбце «{col}».")
            return result
        return float(operators.loc[active, col].map(seconds).sum())
    return {"count": count, "total": total,
            "work": duration("Рабочее время"),
            "calls": duration("Время в звонках"),
            "wait": duration("Время ожидания заявки")}


def cluster_rows(totals, staff):
    count, total = totals["count"], totals["total"]
    def rounded(n):
        return math.floor(n + 0.5)
    # Use a normal H:MM:SS display, including durations below one hour.
    def clock(n):
        seconds = rounded(n)
        hours, rem = divmod(seconds, 3600)
        minutes, sec = divmod(rem, 60)
        return f"{hours}:{minutes:02d}:{sec:02d}"
    return [
        ("1. Кол-во операторов в линии:", str(count), f"({rounded(count / staff * 100)}%)"),
        ("2. Кол-во обработанных заявок:", str(total), ""),
        ("3. Ср. кол-во заявок на оператора:", str(rounded(total / count)), ""),
        ("4. Ср. продуктивные часы:", clock(totals["work"] / count), ""),
        ("5. План:", str(rounded(staff * CLUSTER_PLAN_RATE)), "(45%)"),
        ("6. Ср. время в звонках:", clock(totals["calls"] / count), ""),
        ("7. Ср. время ожидания заявки:", clock(totals["wait"] / total) if total else "—", ""),
    ]


def cluster_picture(rows):
    from matplotlib.figure import Figure
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.patches import Rectangle
    fig = Figure(figsize=(9, 3.8), dpi=150, facecolor="white")
    FigureCanvasAgg(fig)
    ax = fig.add_axes([0.025, 0.045, 0.95, 0.91])
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 8)
    ax.axis("off")
    widths = (0.62, 0.19, 0.19)
    def cell(x, y, width, value, fill="white", bold=False, align="center"):
        ax.add_patch(Rectangle((x, y), width, 1, facecolor=fill, edgecolor="#dedede", linewidth=0.8))
        xpos = x + 0.012 if align == "left" else x + width / 2
        return ax.text(xpos, y + 0.5, value, ha=align, va="center", fontsize=12,
                       color="#171717", fontweight="bold" if bold else "normal")
    title = cell(0, 7, 1, "8 кластер", bold=True)
    fig.canvas.draw()
    bounds = title.get_window_extent(renderer=fig.canvas.get_renderer())
    left, right = ax.transData.inverted().transform([(bounds.x0, bounds.y0 - 1), (bounds.x1, bounds.y0 - 1)])
    ax.plot([left[0], right[0]], [left[1], right[1]], color="#171717", linewidth=1.1)
    for i, (label, number, pct) in enumerate(rows):
        y = 6 - i
        cell(0, y, widths[0], label, align="left")
        cell(widths[0], y, widths[1], number, "#fff5d5" if i == 4 else "white")
        cell(sum(widths[:2]), y, widths[2], pct, bold=i == 0)
    ax.add_patch(Rectangle((0, 0), 1, 8, fill=False, edgecolor="black", linewidth=2))
    out = io.BytesIO()
    fig.savefig(out, format="png", dpi=150, bbox_inches="tight", pad_inches=0.12)
    return out.getvalue()


@dp.message(F.text == "Отчет за кластер")
async def start_cluster_report(message: Message, state: FSMContext):
    await state.clear()
    await state.set_state(ReportFSM.waiting_for_cluster_file)
    await message.answer("8 кластер · Шаг 1 из 2\nОтправь дневную выгрузку «Зарплаты» (.xlsx) по всему кластеру.")


@dp.message(ReportFSM.waiting_for_cluster_file, F.document)
@dp.message(ReportFSM.waiting_for_cluster_staff, F.document)
async def upload_cluster_report(message: Message, state: FSMContext):
    name = message.document.file_name or ""
    if not name.lower().endswith(".xlsx"):
        await message.answer("Нужен Excel-файл .xlsx. Отправь выгрузку ещё раз.")
        return
    dates = salary_period(name)
    if dates and dates[0] != dates[1]:
        await message.answer("Для отчёта за кластер нужна выгрузка за один день.")
        return
    try:
        stream = await bot.download(message.document)
        totals = await asyncio.to_thread(lambda: cluster_totals(pd.read_excel(stream)))
    except ValueError as exc:
        await message.answer(f"Не удалось собрать отчёт: {exc}")
        return
    except Exception:
        await message.answer("Не удалось прочитать Excel. Проверь файл и отправь его повторно.")
        return
    await state.update_data(cluster_totals=totals, cluster_source=name)
    await state.set_state(ReportFSM.waiting_for_cluster_staff)
    await message.answer(f"Файл принят. Операторов в линии: {totals['count']}.\n\n"
                         "Шаг 2 из 2. Введи общий штат кластера одним числом, например 161.")


@dp.message(ReportFSM.waiting_for_cluster_file)
async def remind_cluster_file(message: Message):
    await message.answer("Отправь дневной Excel-файл .xlsx или вернись в главное меню.")


@dp.message(ReportFSM.waiting_for_cluster_staff)
async def finish_cluster_report(message: Message, state: FSMContext):
    raw = (message.text or "").strip()
    if not re.fullmatch(r"[0-9]{1,7}", raw) or int(raw) <= 0:
        await message.answer("Введи положительное целое число — общий штат кластера (например 161).")
        return
    staff = int(raw)
    data = await state.get_data()
    totals = data.get("cluster_totals")
    if not totals:
        await state.set_state(ReportFSM.waiting_for_cluster_file)
        await message.answer("Сначала отправь дневной Excel-файл.")
        return
    rows = cluster_rows(totals, staff)
    report = "<b><u>8 кластер</u></b>\n\n" + "\n".join(
        f"{label} {number}" + (f" {pct}" if pct else "") for label, number, pct in rows)
    try:
        picture = await asyncio.to_thread(cluster_picture, rows)
        if totals["count"] > staff:
            report += "\n\nОбрати внимание: по файлу операторов в линии больше, чем указанный штат."
        await answer_report_card(message, picture, report, filename="cluster-report.png", parse_mode="HTML")
    except Exception:
        await message.answer(report, parse_mode="HTML")
    await state.clear()
    await message.answer("Готово. Для следующего среза снова нажми «Отчет за кластер».",
                         reply_markup=menu_keyboard(MENU_SECTIONS["📊 Срезы и отчёты"] + [[BACK_TO_MENU]]))



# ==================== СБОР ДНЕВНОГО ОТЧЁТА ====================
DAILY_RANK_GROUPS = ("29", "47", "17")
DAILY_RANK_BASELINE_FILE = os.environ.get("KC_RANK_BASELINE_FILE", "daily_rank_baselines.json")
# Итоги полного ноября из предоставленной таблицы фокусировки.
DAILY_RANK_INITIAL = {"2026-11": {"29": [344852, 161468], "47": [229309, 99758], "17": [334470, 93630]}}


def daily_group_selection(raw, available):
    parts = re.split(r"[,;\s]+", (raw or "").strip())
    groups = list(dict.fromkeys(parts))
    if not groups or any(x not in available for x in groups):
        raise ValueError("Введите номера доступных групп через пробел или запятую.")
    return groups


def daily_comparison_sets(raw, available):
    # Commas separate comparison tables; spaces separate groups within a table.
    sets = []
    for segment in (raw or "").split(","):
        groups = list(dict.fromkeys(segment.split()))
        if not groups or any(g not in available for g in groups):
            raise ValueError("Введите доступные группы через пробел, а разные ГП — через запятую. Например: 34 41 42 47, 29 11 17.")
        sets.append(groups)
    return sets


def daily_group_list(groups):
    return ", ".join(sorted(groups, key=int))


def daily_entries_summaries(frame):
    groups, _, _ = generate_zakhod_report_text(frame, "", focus=True)
    valid = [g for g in groups if g["group_num"].isdigit() and g["eval_calls"] > 0]
    if not valid:
        raise ValueError("Нет оценённых звонков по группам.")
    for g in valid:
        if g["zakhod"] < 0 or g["zakhod"] > g["eval_calls"] or g["eval_calls"] > g["calls"]:
            raise ValueError(f"Некорректное количество звонков в группе {g['group_num']}.")
    return valid


def daily_project_name(label):
    return re.sub(r"\s*\([^)]*\)\s*$", "", re.sub(r"^\s*\d+\.\s*", "", str(label))).strip()


def daily_project_map(frame):
    data = frame.assign(_daily_group=group_numbers(frame), _daily_project=frame["Группа"].map(daily_project_name))
    data = data[data["_daily_group"].notna() & frame["Группа"].notna() & data["_daily_project"].ne("")]
    result = {}
    for group, part in data.groupby("_daily_group"):
        projects = list(dict.fromkeys(part["_daily_project"]))
        if len(projects) == 1:
            result[group] = projects[0]
    return result


def daily_entries_text(summaries, selected, project_map):
    # Заходы агрегированы по группе; если в дневном файле её нет, берём карту ГП из настроек.
    mapping = {**CONFIG["groups"], **project_map}
    unknown = [g for g in selected if not mapping.get(g)]
    if unknown:
        raise ValueError("Не определена ГП: " + ", ".join(unknown))
    projects = list(dict.fromkeys(mapping[g] for g in selected))
    blocks = []
    icons = ["🥇", "🥈", "🥉", "4️⃣", "5️⃣", "6️⃣", "7️⃣", "8️⃣", "9️⃣", "🔟"]
    for project in projects:
        members = sorted((g for g in summaries if mapping.get(g["group_num"]) == project),
                         key=lambda item: (-item["pct"], int(item["group_num"])))
        lines = [f"Заходы {project}:"]
        if len(members) < 2:
            lines.append("⚠️ В выгрузке только одна группа этого направления; полный рейтинг недоступен.")
        for i, g in enumerate(members, 1):
            icon = icons[i-1] if i <= len(icons) else f"{i}."
            lead = f" ({g['lead']})" if g["lead"] else ""
            lines.append(f"{icon} {i} место — {g['group_num']} группа{lead}\n"
                         f"🎯 Заходы: {fmt_pct_comma(g['pct'])} ({fmt_int_space(g['zakhod'])} из "
                         f"{fmt_int_space(g['eval_calls'])} оц.) | 📞 Звонков: {fmt_int_space(g['calls'])}")
        blocks.append("\n\n".join(lines))
    return "\n\n\n".join(blocks)


def daily_compare_parts(frame, selected):
    # Compare exactly the requested supervisor groups; individual dialling
    # projects ("Группа") must never remove or add operators to this selection.
    groups = group_numbers(frame)
    selected = list(dict.fromkeys(selected))
    missing = [g for g in selected if g not in set(groups.dropna())]
    if not selected or missing:
        raise ValueError("Нет данных по выбранным группам: " + ", ".join(missing))
    part = frame.loc[groups.isin(selected)].copy()
    directions = {CONFIG["groups"].get(g) for g in selected}
    label = next(iter(directions)) if len(directions) == 1 and None not in directions else "выбранные группы"
    # By default show the supervisor's 47 group when included, otherwise all selected groups.
    caption_groups = ["47"] if "47" in selected else selected
    return [(label, part, caption_groups)]


def daily_rank_snapshot(frame):
    frame = frame.copy()
    frame.columns = frame.columns.astype(str).str.strip()
    rank_col = next((name for name in ("Категория 1-4", "Категория 1–4", "Ранг", "Категория") if name in frame), None)
    if not rank_col or not {"ID", "ФИО", "Ответственный", "Всего"}.issubset(frame):
        raise ValueError("Нужна месячная выгрузка «Зарплаты» с ID, ФИО, Ответственный, Всего и столбцом «Категория 1-4» (ранг).")
    ids = pd.to_numeric(frame["ID"], errors="coerce")
    frame = frame.loc[ids.gt(0) & frame["ФИО"].notna() &
                      ~frame["ФИО"].astype(str).str.match(r"^\s*(итого|всего|среднее)\b", case=False)].copy()
    frame["_group"] = group_numbers(frame)
    frame = frame[frame["_group"].isin(DAILY_RANK_GROUPS)].copy()
    if frame.empty or frame["ID"].duplicated().any():
        raise ValueError("Нет операторов кластера или повторяются ID. Нужна единая выгрузка за период.")
    def numeric(series):
        return pd.to_numeric(series.astype(str).str.replace(r"\s+", "", regex=True)
                             .str.replace(",", ".", regex=False), errors="coerce")
    calls = numeric(frame["Всего"])
    rank = numeric(frame[rank_col])
    if calls.isna().any() or any(not math.isfinite(x) or x < 0 or x % 1 for x in calls):
        raise ValueError("Некорректные значения в столбце «Всего».")
    if (calls.gt(0) & (rank.isna() | rank.lt(1) | ~rank.map(math.isfinite))).any():
        raise ValueError("Есть звонки без корректного ранга. Проверьте столбец «Категория 1-4».")
    frame["_calls"] = calls
    frame["_first_calls"] = calls.where(rank.between(1, 1.5, inclusive="both"), 0)
    result = {}
    for group in DAILY_RANK_GROUPS:
        part = frame[frame["_group"].eq(group)]
        if part.empty:
            raise ValueError(f"В месячной выгрузке отсутствует группа {group}. Нужны 29, 47 и 17.")
        result[group] = [int(part["_calls"].sum()), int(part["_first_calls"].sum())]
    return result


def daily_rank_period(name, kind, day):
    dates = salary_period(name)
    if not dates:
        raise ValueError("В названии файла должны быть две даты периода, как в стандартной выгрузке «Зарплаты».")
    start, end = [datetime.fromisoformat(x).date() for x in dates]
    if kind == "day" and start != end:
        raise ValueError("Нужен срез за один день.")
    if kind == "current" and (start != day.replace(day=1) or not start <= end <= day):
        raise ValueError("Нужна выгрузка с первого числа месяца по дату дневного отчёта включительно (или более ранний срез этого месяца).")
    if kind == "previous":
        last = day.replace(day=1) - timedelta(days=1)
        if start != last.replace(day=1) or end != last:
            raise ValueError("Нужна выгрузка за весь предыдущий календарный месяц.")
    return start, end


def daily_rank_baselines():
    data = dict(DAILY_RANK_INITIAL)
    try:
        with open(DAILY_RANK_BASELINE_FILE, encoding="utf-8") as file:
            saved = json.load(file)
        if isinstance(saved, dict):
            for month, snapshot in saved.items():
                if (isinstance(snapshot, dict) and all(
                    isinstance(snapshot.get(g), list) and len(snapshot[g]) == 2 and
                    all(isinstance(n, int) for n in snapshot[g]) and 0 <= snapshot[g][1] <= snapshot[g][0]
                    for g in DAILY_RANK_GROUPS)):
                    data[month] = snapshot
    except (OSError, ValueError, TypeError):
        pass
    return data


def daily_save_rank_baseline(month, snapshot):
    data = daily_rank_baselines()
    data[month] = snapshot
    tmp = DAILY_RANK_BASELINE_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as file:
        json.dump(data, file, ensure_ascii=False)
    os.replace(tmp, DAILY_RANK_BASELINE_FILE)


def daily_rank_rows(current, previous):
    rows = []
    def item(name, now, old):
        total, first = now
        pct = first / total * 100 if total else None
        old_pct = old[1] / old[0] * 100 if old[0] else None
        delta = pct - old_pct if pct is not None and old_pct is not None else None
        return name, total, first, pct, delta
    for g in DAILY_RANK_GROUPS:
        rows.append(item(g, current[g], previous[g]))
    sums = lambda data: [sum(data[g][i] for g in DAILY_RANK_GROUPS) for i in range(2)]
    rows.append(item("Кластер", sums(current), sums(previous)))
    return rows


def daily_rank_picture(rows, label, previous_month):
    from matplotlib.figure import Figure
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    fig = Figure(figsize=(10.5, 3.4), dpi=160, facecolor="white")
    FigureCanvasAgg(fig)
    ax = fig.add_axes([.025,.07,.95,.81])
    ax.axis("off")
    fig.text(.5,.93,f"Рост 1 ранга · {label}",ha="center",va="center",fontsize=15,fontweight="bold")
    cells = [[g, fmt_int_space(total), fmt_int_space(first), fmt_pct_comma(pct) if pct is not None else "—",
              (f"{delta:+.2f}".replace(".", ",") + " п. п.") if delta is not None else "—"]
             for g,total,first,pct,delta in rows]
    table = ax.table(cellText=cells,colLabels=["Группа","Всего звонков","Звонков\nв 1 ранге","% 1 ранга",f"Динамика к\n{previous_month}"],
                     cellLoc="center",colWidths=[.15,.22,.22,.18,.23],bbox=[0,0,1,1])
    table.auto_set_font_size(False)
    table.set_fontsize(12)
    for (r,c),cell in table.get_celld().items():
        cell.set_edgecolor("#202020")
        cell.set_linewidth(1.0)
        if r==0:
            cell.set_facecolor("#ffefb8" if c==4 else "#fff2cc")
            cell.set_text_props(weight="bold")
        elif r==len(rows):
            cell.set_facecolor("#d0def5")
            cell.set_text_props(weight="bold")
        elif c==0:
            cell.set_facecolor("#d0def5")
            cell.set_text_props(weight="bold")
        if r>0 and c==4 and rows[r-1][4] is not None:
            v=rows[r-1][4]
            cell.set_text_props(color="#237343" if v>0 else "#b82929" if v<0 else "#222222",weight="bold")
    out = io.BytesIO()
    fig.savefig(out,format="png",dpi=160,pad_inches=.15)
    return out.getvalue()


async def daily_read_excel(message):
    if not (message.document.file_name or "").lower().endswith(".xlsx"):
        raise ValueError("Пришлите Excel-файл .xlsx.")
    stream = await bot.download(message.document)
    return await asyncio.to_thread(pd.read_excel, stream)


@dp.message(F.text == "Собрать дневной отчет")
async def start_daily_report(message: Message, state: FSMContext):
    await state.clear()
    await state.set_state(ReportFSM.daily_entries_file)
    await message.answer("Дневной отчёт · 1/4\nПришлите Excel «Заходы» за нужный отчётный период по всем группам прозвона.")


@dp.message(ReportFSM.daily_entries_file, F.document)
async def upload_daily_entries(message: Message, state: FSMContext):
    try:
        frame = await daily_read_excel(message)
        summary = await asyncio.to_thread(daily_entries_summaries, frame)
    except (ValueError, KeyError, OSError, BadZipFile, TelegramAPIError) as exc:
        await message.answer(f"Не удалось прочитать заходы: {exc}")
        return
    await state.update_data(daily_entries=summary)
    await state.set_state(ReportFSM.daily_entries_groups)
    await message.answer("Какие группы нужны по заходам? Например: 29 17 47.\n"
                         "Бот выведет рейтинг всех групп их направлений из файла.\n"
                         "Доступны: " + daily_group_list([g["group_num"] for g in summary]))


@dp.message(ReportFSM.daily_entries_groups, F.text)
async def select_daily_entries(message: Message, state: FSMContext):
    data = await state.get_data()
    try:
        selected = daily_group_selection(message.text, {g["group_num"] for g in data["daily_entries"]})
    except ValueError as exc:
        await message.answer(str(exc))
        return
    await state.update_data(daily_entries_targets=selected)
    await state.set_state(ReportFSM.daily_salary_file)
    await message.answer("2/4 · Пришлите «Зарплаты» за один день по всем группам нужных ГП для сравнительных таблиц.")


@dp.message(ReportFSM.daily_salary_file, F.document)
async def upload_daily_salary(message: Message, state: FSMContext):
    try:
        _, day = daily_rank_period(message.document.file_name, "day", None)
        frame = await daily_read_excel(message)
        frame = prepare_salary(frame)
        if not {"Группа", "За период"}.issubset(frame):
            raise ValueError("Не хватает столбцов «Группа» и «За период».")
        shifts = pd.to_numeric(frame["Смен"], errors="coerce")
        if shifts.isna().any() or shifts.gt(1).any() or shifts.lt(0).any():
            raise ValueError("В дневном срезе должны быть только смены за один день.")
        frame = frame.loc[shifts.gt(0) & group_numbers(frame).notna()].copy()
        if frame.empty:
            raise ValueError("Нет строк с отработанными сменами.")
        data = await state.get_data()
        entries_text = daily_entries_text(data["daily_entries"], data["daily_entries_targets"], daily_project_map(frame))
    except (ValueError, KeyError, OSError, BadZipFile, TelegramAPIError) as exc:
        await message.answer(f"Не удалось прочитать дневной срез: {exc}")
        return
    await state.update_data(daily_salary=frame, daily_day=day.isoformat(), daily_entries_text=entries_text)
    await state.set_state(ReportFSM.daily_comp_groups)
    await message.answer("Введите группы для сравнения. Пробел — группы внутри одной таблицы, запятая — новая таблица.\n"
                         "Например: 34 41 42 47, 29 11 17.\n"
                         "Учитываются все операторы по ответственному, независимо от направления прозвона.\n"
                         "Доступны: " + daily_group_list(set(group_numbers(frame))))


@dp.message(ReportFSM.daily_comp_groups, F.text)
async def select_daily_comparisons(message: Message, state: FSMContext):
    data = await state.get_data()
    try:
        selected = daily_comparison_sets(message.text, set(group_numbers(data["daily_salary"])))
    except ValueError as exc:
        await message.answer(str(exc))
        return
    await state.update_data(daily_comp_sets=selected)
    await state.set_state(ReportFSM.daily_rank_file)
    await message.answer("3/4 · Пришлите «Зарплаты» с 1-го числа текущего месяца по дату отчёта. "
                         "Нужны группы 29, 47 и 17 и поле «Категория 1-4» для доли звонков первого ранга.")


@dp.message(ReportFSM.daily_rank_file, F.document)
async def upload_daily_current_rank(message: Message, state: FSMContext):
    data = await state.get_data()
    day = datetime.fromisoformat(data["daily_day"]).date()
    try:
        start, end = daily_rank_period(message.document.file_name, "current", day)
        frame = await daily_read_excel(message)
        current = await asyncio.to_thread(daily_rank_snapshot, frame)
    except (ValueError, KeyError, OSError, BadZipFile, TelegramAPIError) as exc:
        await message.answer(f"Не удалось рассчитать первый ранг: {exc}")
        return
    previous_month = (day.replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
    await state.update_data(daily_rank_current=current, daily_rank_label=f"{start:%d.%m}–{end:%d.%m}",
                            daily_rank_end=end.isoformat(), daily_previous_month=previous_month)
    await state.set_state(ReportFSM.daily_previous_file)
    previous = daily_rank_baselines().get(previous_month)
    if previous:
        await message.answer(f"4/4 · Итоги за {previous_month} уже сохранены. Можно использовать их или прислать обновлённый Excel за весь прошлый месяц.",
                             reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(
                                 text="✅ Собрать с сохранённым месяцем", callback_data="daily_rank_saved")]]))
    else:
        await message.answer(f"4/4 · Пришлите «Зарплаты» за весь прошлый месяц ({previous_month}). "
                             "Бот запомнит только групповые суммы для следующих отчётов.")


@dp.callback_query(ReportFSM.daily_previous_file, F.data == "daily_rank_saved")
async def daily_use_previous(call: CallbackQuery, state: FSMContext):
    await call.answer()
    data = await state.get_data()
    previous = daily_rank_baselines().get(data["daily_previous_month"])
    if previous is None:
        await call.message.answer("Пока нет сохранённых данных. Пришлите файл за прошлый месяц.")
        return
    await deliver_daily_report(call.message, state, previous)


@dp.message(ReportFSM.daily_previous_file, F.document)
async def upload_daily_previous_rank(message: Message, state: FSMContext):
    data = await state.get_data()
    day = datetime.fromisoformat(data["daily_day"]).date()
    try:
        daily_rank_period(message.document.file_name, "previous", day)
        frame = await daily_read_excel(message)
        previous = await asyncio.to_thread(daily_rank_snapshot, frame)
    except (ValueError, KeyError, OSError, BadZipFile, TelegramAPIError) as exc:
        await message.answer(f"Не удалось рассчитать прошлый месяц: {exc}")
        return
    try:
        daily_save_rank_baseline(data["daily_previous_month"], previous)
    except OSError:
        await message.answer("Не удалось сохранить прошлый месяц на диске, но отчёт будет собран.")
    await deliver_daily_report(message, state, previous)


async def deliver_daily_report(message, state, previous):
    data = await state.get_data()
    current = data["daily_rank_current"]
    label = data["daily_rank_label"]
    month = data["daily_previous_month"]
    rows = daily_rank_rows(current, previous)
    image = await asyncio.to_thread(daily_rank_picture, rows, label, month)
    try:
        for chunk in split_text(data["daily_entries_text"]):
            await message.answer(chunk)
        for group_set in data["daily_comp_sets"]:
            for project, frame, selected in daily_compare_parts(data["daily_salary"], group_set):
                await process_comparative_report(message, frame, False, daily_targets=selected, daily_project=project)
        await answer_report_card(message, image,
                                 f"Динамика к полному месяцу {month}, в процентных пунктах.\nПервый ранг: категория от 1 до 1,5 включительно.",
                                 filename="first-rank.png")
    except (ValueError, KeyError, OSError, TelegramAPIError) as exc:
        await message.answer(f"Не удалось завершить отправку отчёта: {exc}. Можно повторить сбор.")
        return
    end = datetime.fromisoformat(data["daily_rank_end"]).date()
    if (end + timedelta(days=1)).month != end.month:
        try:
            daily_save_rank_baseline(end.strftime("%Y-%m"), current)
        except OSError:
            await message.answer("Не удалось сохранить итог завершённого месяца на диске.")
    await state.clear()
    await message.answer("✅ Дневной отчёт собран. Скриншоты отработок, тренингов и прослушек добавьте вручную.",
                         reply_markup=menu_keyboard(MENU_SECTIONS["📊 Срезы и отчёты"] + [[BACK_TO_MENU]]))


@dp.message(F.document)
async def explain_report_upload(message: Message):
    await message.answer(
        "Файл получен. Для месячного KPI нажми «Рейтинг 8 кластер» и отправь Excel ещё раз. "
        "Для месячного среза выбери «Результаты за месяц»."
    )


async def main():
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
