import asyncio
import logging
from aiogram import Bot, Dispatcher, F
from aiogram.types import Message, CallbackQuery, Video, Document
from aiogram.filters import CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.utils.keyboard import InlineKeyboardBuilder

import os
TOKEN = os.getenv("BOT_TOKEN", "8810170673:AAEh1bLTU_OdJ_bGhfrLqcvCRVXDceYwisc")

logging.basicConfig(level=logging.INFO)
bot = Bot(token=TOKEN)
dp = Dispatcher(storage=MemoryStorage())

# --- База данных в памяти (потом заменишь на реальную БД) ---
users = {}       # user_id -> {"role": "streamer"/"editor", "name": str}
editors = {}     # user_id -> {"name", "price", "spec", "works": [file_id,...]}
orders = {}      # order_id -> {"streamer_id", "vod", "game", "count", "editor_id", "status"}
order_counter = [0]

# --- Состояния ---
class RegStates(StatesGroup):
    choosing_role = State()
    editor_name = State()
    editor_price = State()
    editor_spec = State()

class OrderStates(StatesGroup):
    vod_link = State()
    game = State()
    clip_count = State()
    choosing_editor = State()

class WorkStates(StatesGroup):
    uploading = State()

class DeliveryStates(StatesGroup):
    order_id = State()
    uploading = State()

# --- Хелперы ---
def make_order_id():
    order_counter[0] += 1
    return order_counter[0]

def editors_list_kb(exclude_id=None):
    kb = InlineKeyboardBuilder()
    for eid, edata in editors.items():
        if eid == exclude_id:
            continue
        kb.button(
            text=f"{edata['name']} — {edata['price']} руб | {edata['spec']}",
            callback_data=f"pick_editor:{eid}"
        )
    kb.button(text="◀️ Назад", callback_data="back_to_menu")
    kb.adjust(1)
    return kb.as_markup()

def main_menu_kb(role):
    kb = InlineKeyboardBuilder()
    if role == "streamer":
        kb.button(text="📋 Создать заказ", callback_data="new_order")
        kb.button(text="👥 Список монтажёров", callback_data="editors_list")
        kb.button(text="📦 Мои заказы", callback_data="my_orders")
    else:
        kb.button(text="📁 Мои работы", callback_data="my_works")
        kb.button(text="➕ Добавить работу", callback_data="add_work")
        kb.button(text="📬 Входящие заказы", callback_data="incoming_orders")
    kb.adjust(1)
    return kb.as_markup()

# --- /start ---
@dp.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext):
    uid = message.from_user.id
    if uid in users:
        role = users[uid]["role"]
        await message.answer(
            f"С возвращением! Ты зарегистрирован как {'стример' if role == 'streamer' else 'монтажёр'}.",
            reply_markup=main_menu_kb(role)
        )
        return
    kb = InlineKeyboardBuilder()
    kb.button(text="🎮 Я стример", callback_data="role:streamer")
    kb.button(text="🎬 Я монтажёр", callback_data="role:editor")
    kb.adjust(2)
    await message.answer(
        "Привет! Это биржа стримерского монтажа.\n\nКто ты?",
        reply_markup=kb.as_markup()
    )
    await state.set_state(RegStates.choosing_role)

# --- Выбор роли ---
@dp.callback_query(F.data.startswith("role:"))
async def choose_role(call: CallbackQuery, state: FSMContext):
    role = call.data.split(":")[1]
    uid = call.from_user.id
    if role == "streamer":
        users[uid] = {"role": "streamer", "name": call.from_user.first_name}
        await call.message.edit_text(
            "Отлично! Ты зарегистрирован как стример. Что делаем?",
            reply_markup=main_menu_kb("streamer")
        )
        await state.clear()
    else:
        await call.message.edit_text("Как тебя зовут / твой ник?")
        await state.set_state(RegStates.editor_name)

@dp.message(RegStates.editor_name)
async def editor_name(message: Message, state: FSMContext):
    await state.update_data(name=message.text)
    await message.answer("Сколько берёшь за 1 тикток? (только цифра, в рублях)")
    await state.set_state(RegStates.editor_price)

@dp.message(RegStates.editor_price)
async def editor_price(message: Message, state: FSMContext):
    if not message.text.isdigit():
        await message.answer("Введи только цифру, например: 300")
        return
    await state.update_data(price=message.text)
    await message.answer("Твоя специализация? (например: CS2, Minecraft, IRL, любая)")
    await state.set_state(RegStates.editor_spec)

@dp.message(RegStates.editor_spec)
async def editor_spec(message: Message, state: FSMContext):
    uid = message.from_user.id
    data = await state.get_data()
    users[uid] = {"role": "editor", "name": data["name"]}
    editors[uid] = {
        "name": data["name"],
        "price": data["price"],
        "spec": message.text,
        "works": []
    }
    await message.answer(
        f"Готово! Профиль создан:\n"
        f"Ник: {data['name']}\n"
        f"Цена: {data['price']} руб/клип\n"
        f"Спец: {message.text}\n\n"
        f"Добавь примеры своих работ чтобы стримеры тебя выбирали 👇",
        reply_markup=main_menu_kb("editor")
    )
    await state.clear()

# --- Добавление работ монтажёром ---
@dp.callback_query(F.data == "add_work")
async def add_work_start(call: CallbackQuery, state: FSMContext):
    await call.message.edit_text(
        "Отправь видео-пример своей работы (видео или файл).\n"
        "Можно несколько штук подряд, потом нажми /done"
    )
    await state.set_state(WorkStates.uploading)

@dp.message(WorkStates.uploading, F.video)
async def receive_work_video(message: Message, state: FSMContext):
    uid = message.from_user.id
    if uid not in editors:
        await message.answer("Сначала зарегистрируйся как монтажёр через /start")
        return
    editors[uid]["works"].append({"type": "video", "file_id": message.video.file_id})
    await message.answer(f"✅ Работа добавлена! Всего: {len(editors[uid]['works'])} шт. Отправь ещё или напиши /done")

@dp.message(WorkStates.uploading, F.document)
async def receive_work_doc(message: Message, state: FSMContext):
    uid = message.from_user.id
    if uid not in editors:
        await message.answer("Сначала зарегистрируйся как монтажёр через /start")
        return
    editors[uid]["works"].append({"type": "document", "file_id": message.document.file_id})
    await message.answer(f"✅ Работа добавлена! Всего: {len(editors[uid]['works'])} шт. Отправь ещё или напиши /done")

@dp.message(WorkStates.uploading, F.text == "/done")
async def done_uploading(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("Работы сохранены!", reply_markup=main_menu_kb("editor"))

# --- Просмотр своих работ ---
@dp.callback_query(F.data == "my_works")
async def my_works(call: CallbackQuery):
    uid = call.from_user.id
    if uid not in editors or not editors[uid]["works"]:
        await call.message.edit_text(
            "У тебя пока нет загруженных работ.",
            reply_markup=main_menu_kb("editor")
        )
        return
    await call.message.edit_text(f"Твои работы ({len(editors[uid]['works'])} шт):")
    for w in editors[uid]["works"]:
        if w["type"] == "video":
            await call.message.answer_video(w["file_id"])
        else:
            await call.message.answer_document(w["file_id"])

# --- Список монтажёров для стримера ---
@dp.callback_query(F.data == "editors_list")
async def show_editors(call: CallbackQuery):
    if not editors:
        await call.message.edit_text(
            "Пока нет зарегистрированных монтажёров.",
            reply_markup=main_menu_kb("streamer")
        )
        return
    await call.message.edit_text(
        "Выбери монтажёра чтобы посмотреть его работы:",
        reply_markup=editors_list_kb()
    )

@dp.callback_query(F.data.startswith("pick_editor:"))
async def view_editor(call: CallbackQuery, state: FSMContext):
    eid = int(call.data.split(":")[1])
    edata = editors.get(eid)
    if not edata:
        await call.answer("Монтажёр не найден")
        return

    fsm_data = await state.get_data()
    in_order = fsm_data.get("in_order", False)

    kb = InlineKeyboardBuilder()
    if edata["works"]:
        kb.button(text="🎬 Посмотреть работы", callback_data=f"see_works:{eid}")
    if in_order:
        kb.button(text="✅ Выбрать этого монтажёра", callback_data=f"confirm_editor:{eid}")
    kb.button(text="◀️ Назад к списку", callback_data="editors_list")
    kb.adjust(1)

    await call.message.edit_text(
        f"👤 {edata['name']}\n"
        f"💰 {edata['price']} руб/клип\n"
        f"🎮 Специализация: {edata['spec']}\n"
        f"📁 Работ в портфолио: {len(edata['works'])}",
        reply_markup=kb.as_markup()
    )

@dp.callback_query(F.data.startswith("see_works:"))
async def see_works(call: CallbackQuery):
    eid = int(call.data.split(":")[1])
    edata = editors.get(eid)
    if not edata or not edata["works"]:
        await call.answer("Работ нет")
        return
    await call.message.answer(f"Работы монтажёра {edata['name']}:")
    for w in edata["works"]:
        if w["type"] == "video":
            await call.message.answer_video(w["file_id"])
        else:
            await call.message.answer_document(w["file_id"])

# --- Создание заказа ---
@dp.callback_query(F.data == "new_order")
async def new_order(call: CallbackQuery, state: FSMContext):
    await call.message.edit_text(
        "Скинь ссылку на VOD (Google Drive, Яндекс.Диск, или любое облако):"
    )
    await state.set_state(OrderStates.vod_link)

@dp.message(OrderStates.vod_link)
async def order_vod(message: Message, state: FSMContext):
    await state.update_data(vod=message.text)
    await message.answer("В какую игру стримил? (CS2, Minecraft, IRL и т.д.)")
    await state.set_state(OrderStates.game)

@dp.message(OrderStates.game)
async def order_game(message: Message, state: FSMContext):
    await state.update_data(game=message.text)
    await message.answer("Сколько тиктоков нужно нарезать?")
    await state.set_state(OrderStates.clip_count)

@dp.message(OrderStates.clip_count)
async def order_clip_count(message: Message, state: FSMContext):
    if not message.text.isdigit():
        await message.answer("Введи число, например: 5")
        return
    await state.update_data(clip_count=message.text, in_order=True)
    if not editors:
        await message.answer(
            "Пока нет доступных монтажёров. Попробуй позже.",
            reply_markup=main_menu_kb("streamer")
        )
        await state.clear()
        return
    await message.answer(
        "Выбери монтажёра. Можешь нажать на него чтобы посмотреть работы:",
        reply_markup=editors_list_kb()
    )
    await state.set_state(OrderStates.choosing_editor)

@dp.callback_query(OrderStates.choosing_editor, F.data.startswith("confirm_editor:"))
async def confirm_editor(call: CallbackQuery, state: FSMContext):
    eid = int(call.data.split(":")[1])
    data = await state.get_data()
    uid = call.from_user.id
    oid = make_order_id()
    edata = editors[eid]

    orders[oid] = {
        "streamer_id": uid,
        "vod": data["vod"],
        "game": data["game"],
        "count": data["clip_count"],
        "editor_id": eid,
        "status": "новый"
    }

    # Уведомляем монтажёра
    kb = InlineKeyboardBuilder()
    kb.button(text="✅ Принять", callback_data=f"accept:{oid}")
    kb.button(text="❌ Отклонить", callback_data=f"decline:{oid}")
    kb.adjust(2)

    try:
        await bot.send_message(
            eid,
            f"🔔 Новый заказ #{oid}!\n\n"
            f"🎮 Игра: {data['game']}\n"
            f"✂️ Клипов: {data['clip_count']}\n"
            f"🔗 VOD: {data['vod']}\n\n"
            f"Принять заказ?",
            reply_markup=kb.as_markup()
        )
    except Exception:
        pass

    await call.message.edit_text(
        f"✅ Заказ #{oid} отправлен монтажёру {edata['name']}!\n"
        f"Ждём подтверждения.",
        reply_markup=main_menu_kb("streamer")
    )
    await state.clear()

# --- Монтажёр принимает/отклоняет ---
@dp.callback_query(F.data.startswith("accept:"))
async def accept_order(call: CallbackQuery):
    oid = int(call.data.split(":")[1])
    if oid not in orders:
        await call.answer("Заказ не найден")
        return
    orders[oid]["status"] = "в работе"
    streamer_id = orders[oid]["streamer_id"]
    await call.message.edit_text(f"✅ Заказ #{oid} принят! Удачи в работе.")
    try:
        await bot.send_message(
            streamer_id,
            f"🎬 Монтажёр принял твой заказ #{oid}! Скоро будут клипы."
        )
    except Exception:
        pass

@dp.callback_query(F.data.startswith("decline:"))
async def decline_order(call: CallbackQuery):
    oid = int(call.data.split(":")[1])
    if oid not in orders:
        await call.answer("Заказ не найден")
        return
    orders[oid]["status"] = "отклонён"
    streamer_id = orders[oid]["streamer_id"]
    await call.message.edit_text(f"❌ Заказ #{oid} отклонён.")
    try:
        await bot.send_message(
            streamer_id,
            f"😔 Монтажёр отклонил заказ #{oid}. Попробуй выбрать другого.",
            reply_markup=main_menu_kb("streamer")
        )
    except Exception:
        pass

# --- Сдача готовых клипов ---
@dp.callback_query(F.data == "incoming_orders")
async def incoming_orders(call: CallbackQuery):
    uid = call.from_user.id
    my = [(oid, o) for oid, o in orders.items() if o["editor_id"] == uid]
    if not my:
        await call.message.edit_text("Входящих заказов нет.", reply_markup=main_menu_kb("editor"))
        return
    kb = InlineKeyboardBuilder()
    for oid, o in my:
        kb.button(text=f"#{oid} {o['game']} — {o['status']}", callback_data=f"order_detail:{oid}")
    kb.button(text="◀️ Назад", callback_data="back_to_menu")
    kb.adjust(1)
    await call.message.edit_text("Твои заказы:", reply_markup=kb.as_markup())

@dp.callback_query(F.data.startswith("order_detail:"))
async def order_detail(call: CallbackQuery, state: FSMContext):
    oid = int(call.data.split(":")[1])
    o = orders.get(oid)
    if not o:
        await call.answer("Заказ не найден")
        return
    kb = InlineKeyboardBuilder()
    if o["status"] == "в работе":
        kb.button(text="📤 Сдать клипы", callback_data=f"deliver:{oid}")
    kb.button(text="◀️ Назад", callback_data="incoming_orders")
    kb.adjust(1)
    await call.message.edit_text(
        f"Заказ #{oid}\n"
        f"🎮 Игра: {o['game']}\n"
        f"✂️ Клипов: {o['count']}\n"
        f"🔗 VOD: {o['vod']}\n"
        f"📊 Статус: {o['status']}",
        reply_markup=kb.as_markup()
    )

@dp.callback_query(F.data.startswith("deliver:"))
async def deliver_start(call: CallbackQuery, state: FSMContext):
    oid = int(call.data.split(":")[1])
    await state.update_data(deliver_oid=oid)
    await call.message.edit_text(
        "Отправь готовые клипы (видео или файлы). Когда всё отправил — напиши /done"
    )
    await state.set_state(DeliveryStates.uploading)

@dp.message(DeliveryStates.uploading, F.video | F.document)
async def receive_delivery(message: Message, state: FSMContext):
    data = await state.get_data()
    oid = data.get("deliver_oid")
    o = orders.get(oid)
    if not o:
        return
    streamer_id = o["streamer_id"]
    try:
        if message.video:
            await bot.send_video(
                streamer_id,
                message.video.file_id,
                caption=f"🎬 Готовый клип по заказу #{oid}"
            )
        else:
            await bot.send_document(
                streamer_id,
                message.document.file_id,
                caption=f"🎬 Готовый клип по заказу #{oid}"
            )
        await message.answer("✅ Клип отправлен стримеру! Отправь ещё или напиши /done")
    except Exception:
        await message.answer("Не смог доставить клип стримеру, попробуй ещё раз")

@dp.message(DeliveryStates.uploading, F.text == "/done")
async def delivery_done(message: Message, state: FSMContext):
    data = await state.get_data()
    oid = data.get("deliver_oid")
    if oid and oid in orders:
        orders[oid]["status"] = "выполнен"
        streamer_id = orders[oid]["streamer_id"]
        try:
            await bot.send_message(
                streamer_id,
                f"🎉 Заказ #{oid} выполнен! Все клипы доставлены."
            )
        except Exception:
            pass
    await state.clear()
    await message.answer("Заказ закрыт!", reply_markup=main_menu_kb("editor"))

# --- Мои заказы (стример) ---
@dp.callback_query(F.data == "my_orders")
async def my_orders(call: CallbackQuery):
    uid = call.from_user.id
    my = [(oid, o) for oid, o in orders.items() if o["streamer_id"] == uid]
    if not my:
        await call.message.edit_text("У тебя пока нет заказов.", reply_markup=main_menu_kb("streamer"))
        return
    text = "Твои заказы:\n\n"
    for oid, o in my:
        text += f"#{oid} | {o['game']} | {o['count']} клипов | {o['status']}\n"
    await call.message.edit_text(text, reply_markup=main_menu_kb("streamer"))

# --- Назад в меню ---
@dp.callback_query(F.data == "back_to_menu")
async def back_to_menu(call: CallbackQuery):
    uid = call.from_user.id
    role = users.get(uid, {}).get("role", "streamer")
    await call.message.edit_text("Главное меню:", reply_markup=main_menu_kb(role))

async def main():
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
