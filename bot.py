import os
import uuid
import time
import shutil
from datetime import datetime
from threading import Thread
import pytz
import psutil
from flask import Flask
from motor.motor_asyncio import AsyncIOMotorClient
from pyrogram import Client, filters
from pyrogram.types import InlineKeyboardMarkup, InlineKeyboardButton, CallbackQuery, Message

# ================= CONFIGURATION =================
API_ID = int(os.environ.get("API_ID", "0"))
API_HASH = os.environ.get("API_HASH", "")
BOT_TOKEN = os.environ.get("BOT_TOKEN", "")
MONGO_URI = os.environ.get("MONGO_URI", "")
ADMINS = [int(x) for x in os.environ.get("ADMINS", "").split() if x.isdigit()]
FILE_STORE_BOT = os.environ.get("FILE_STORE_BOT", "AeroFilesStores_bot").lstrip("@")
MADE_FOR_BOT = os.environ.get("MADE_FOR_BOT", "Aero_Anime_Index").lstrip("@")
UPDATES_CHANNEL = os.environ.get("UPDATES_CHANNEL", "Aero_Unity").lstrip("@")
SUPPORT_GROUP = os.environ.get("SUPPORT_GROUP", "Coders_Grp").lstrip("@")
DEVELOPER_USERNAME = os.environ.get("DEVELOPER_USERNAME", "Mr_Mohammed_29").lstrip("@")
BUILD_VERSION = os.environ.get("BUILD_VERSION", "v1.2.0")
TIMEZONE = os.environ.get("TIMEZONE", "Asia/Kolkata")
PORT = int(os.environ.get("PORT", 8080))

START_TIME = time.time()
tz = pytz.timezone(TIMEZONE)

# ================= FLASK HEALTH CHECK (RENDER 24/7) =================
web_app = Flask(__name__)

@web_app.route("/")
def health_check():
    return "Bot is alive and running 24/7!", 200

def run_flask():
    web_app.run(host="0.0.0.0", port=PORT)

# ================= DATABASE SETUP =================
mongo_client = AsyncIOMotorClient(MONGO_URI)
db = mongo_client["QualityGatewayBot"]
posts_col = db["posts"]
users_col = db["users"]

# ================= PYROGRAM CLIENT =================
app = Client(
    "QualityGatewayBot",
    api_id=API_ID,
    api_hash=API_HASH,
    bot_token=BOT_TOKEN
)

# In-memory state tracker for admin /add and /edit wizards
admin_states = {}

QUALITY_OPTIONS = ["𝟺𝟾𝟶ᴘ", "𝟽𝟸𝟶ᴘ", "𝟷𝟶𝟾𝟶ᴘ", "HDRɪᴘ", "𝟺ᴋ"]


def format_bytes(num_bytes: float) -> str:
    for unit in ["B", "KB", "MB", "GB", "TB"]:
        if num_bytes < 1024.0:
            return f"{num_bytes:.1f} {unit}"
        num_bytes /= 1024.0
    return f"{num_bytes:.1f} PB"


def format_uptime(seconds: float) -> str:
    total_sec = int(seconds)
    days, rem = divmod(total_sec, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, secs = divmod(rem, 60)
    parts = []
    if days:
        parts.append(f"{days}d")
    if hours:
        parts.append(f"{hours}h")
    if minutes:
        parts.append(f"{minutes}m")
    parts.append(f"{secs}s")
    return " ".join(parts)


def normalize_genlink(raw_input: str) -> str:
    """Accepts a full t.me URL or a raw start payload/genlink and normalizes it."""
    val = raw_input.strip()
    if val.startswith(("https://t.me/", "http://t.me/", "https://telegram.me/")):
        return val
    payload = val.lstrip("/")
    if payload.startswith("?start="):
        payload = payload.replace("?start=", "", 1)
    return f"https://t.me/{FILE_STORE_BOT}?start={payload}"


def build_start_text(message_or_user) -> str:
    user = message_or_user.from_user if hasattr(message_or_user, "from_user") else message_or_user
    username = f"@{user.username}" if user and user.username else (user.first_name if user else "User")
    text = f"Hello {username}\n\n**Welcome To Aero Gateway Bot**\n\n**Im Loyal To My Owner**"
    if user and user.id in ADMINS:
        text += (
            "\n\n🛠 **Admin Commands:**\n"
            "• `/add` - Create a new quality post\n"
            "• `/edit <post_id>` - Edit title, audio, or quality links\n"
            "• `/delete <post_id>` - Delete a post\n"
            "• `/posts` - List all saved posts\n"
            "• `/stats` - View bot statistics\n"
            "• `/uptime` - Check bot uptime\n"
            "• `/usage` - View system & bot stats"
        )
    return text


def get_start_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("• ᴀʙᴏᴜᴛ •", callback_data="about_btn")],
        [
            InlineKeyboardButton("• ᴜᴘᴅᴀᴛᴇs •", url=f"https://t.me/{UPDATES_CHANNEL}"),
            InlineKeyboardButton("• sᴜᴘᴘᴏʀᴛ •", url=f"https://t.me/{SUPPORT_GROUP}")
        ]
    ])


def get_about_text() -> str:
    return (
        f"**Mᴀᴅᴇ Fᴏʀ : @{MADE_FOR_BOT}**\n"
        f"**Lɪʙʀᴀʀʏ : Pʏʀᴏɢʀᴀᴍ**\n"
        f"**Lᴀɴɢᴜᴀɢᴇ : Pʏᴛʜᴏɴ 𝟹**\n"
        f"**ᴜᴘᴅᴀᴛᴇs : [Aero Unity](https://t.me/{UPDATES_CHANNEL})**\n"
        f"**Dᴇᴠᴇʟᴏᴘᴇʀ : [Mohammed](https://t.me/{DEVELOPER_USERNAME})**\n"
        f"**Bᴜɪʟᴅ Vᴇʀsɪᴏɴ : {BUILD_VERSION}**"
    )


def get_about_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("• ʜᴏᴍᴇ •", callback_data="home_btn")]
    ])


async def get_usage_stats_text() -> str:
    cpu_percent = psutil.cpu_percent(interval=0.3)
    mem = psutil.virtual_memory()
    disk = shutil.disk_usage("/")

    total_users = await users_col.count_documents({})
    all_posts = await posts_col.find({}).to_list(length=None)
    links_stored = sum(len(p.get("qualities", {})) for p in all_posts)

    ram_text = f"{format_bytes(mem.used)} / {format_bytes(mem.total)} ({mem.percent}%)"
    space_text = f"{format_bytes(disk.used)} / {format_bytes(disk.total)} ({(disk.used / disk.total) * 100:.1f}%)"

    return (
        f"**Cpu** : {cpu_percent}%\n"
        f"**Ram** : {ram_text}\n"
        f"**Space** : {space_text}\n"
        f"**Links stored** : {links_stored}\n"
        f"**Users** : {total_users}\n"
        f"**Status : operational 100 %**"
    )


def get_add_quality_keyboard(added_qualities: dict):
    buttons = []
    row = []
    for q in QUALITY_OPTIONS:
        label = f"✅ {q}" if q in added_qualities else f"➕ {q}"
        row.append(InlineKeyboardButton(label, callback_data=f"add_q_{q}"))
        if len(row) == 3:
            buttons.append(row)
            row = []
    if row:
        buttons.append(row)

    if added_qualities:
        buttons.append([InlineKeyboardButton("🚀 Done & Generate Link", callback_data="add_finish")])
    buttons.append([InlineKeyboardButton("❌ Cancel", callback_data="wizard_cancel")])
    return InlineKeyboardMarkup(buttons)


def get_edit_menu_keyboard(post_id: str, qualities: dict):
    buttons = [
        [
            InlineKeyboardButton("✏️ Edit Title", callback_data=f"edit_title_{post_id}"),
            InlineKeyboardButton("🔊 Edit Audio", callback_data=f"edit_audio_{post_id}")
        ]
    ]
    row = []
    for q in QUALITY_OPTIONS:
        status = "✅" if q in qualities else "➕"
        row.append(InlineKeyboardButton(f"{status} {q}", callback_data=f"edit_q_{post_id}_{q}"))
        if len(row) == 3:
            buttons.append(row)
            row = []
    if row:
        buttons.append(row)

    if qualities:
        rem_row = []
        for q in QUALITY_OPTIONS:
            if q in qualities:
                rem_row.append(InlineKeyboardButton(f"🗑 {q}", callback_data=f"rem_q_{post_id}_{q}"))
                if len(rem_row) == 3:
                    buttons.append(rem_row)
                    rem_row = []
        if rem_row:
            buttons.append(rem_row)

    buttons.append([InlineKeyboardButton("✅ Done Editing", callback_data="wizard_cancel")])
    return InlineKeyboardMarkup(buttons)


# ================= COMMANDS =================

@app.on_message(filters.command("start") & filters.private)
async def start_handler(client: Client, message: Message):
    user_id = message.from_user.id
    await users_col.update_one({"_id": user_id}, {"$set": {"_id": user_id}}, upsert=True)

    if len(message.command) > 1 and message.command[1].startswith("post_"):
        post_id = message.command[1].replace("post_", "", 1)
        post = await posts_col.find_one({"_id": post_id})

        if not post:
            return await message.reply_text("❌ **Invalid or expired link!**")

        title = post.get("title", "Unknown Title")
        audio = post.get("audio", "Unknown Audio")
        qualities = post.get("qualities", {})

        buttons = []
        row = []
        for q in QUALITY_OPTIONS:
            if q in qualities:
                row.append(InlineKeyboardButton(f"• {q} •", url=qualities[q]))
                if len(row) == 2:
                    buttons.append(row)
                    row = []
        if row:
            buttons.append(row)

        buttons.append([
            InlineKeyboardButton("• ᴜᴘᴅᴀᴛᴇs •", url=f"https://t.me/{UPDATES_CHANNEL}"),
            InlineKeyboardButton("• sᴜᴘᴘᴏʀᴛ •", url=f"https://t.me/{SUPPORT_GROUP}")
        ])

        caption = (
            f"**Tɪᴛʟᴇ :** `{title}`\n\n"
            f"**Aᴜᴅɪᴏ :** `{audio}`\n\n"
            f"👇 **Select your preferred quality below:**"
        )
        return await message.reply_text(
            caption,
            reply_markup=InlineKeyboardMarkup(buttons),
            disable_web_page_preview=True
        )

    await message.reply_text(
        build_start_text(message),
        reply_markup=get_start_keyboard(),
        disable_web_page_preview=True
    )


@app.on_message(filters.command("usage") & filters.private)
async def usage_command(client: Client, message: Message):
    user_id = message.from_user.id
    if user_id not in ADMINS:
        return await message.reply_text("⛔ **You are not authorized to use this command.**")

    await users_col.update_one({"_id": user_id}, {"$set": {"_id": user_id}}, upsert=True)

    status_msg = await message.reply_text("Extracting stats")
    stats_text = await get_usage_stats_text()
    await status_msg.edit_text(
        stats_text,
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("• Close •", callback_data="close_btn")]
        ]),
        disable_web_page_preview=True
    )

@app.on_message(filters.command("uptime") & filters.private)
async def uptime_command(client: Client, message: Message):
    now_ist = datetime.now(tz).strftime("%Y-%m-%d %H:%M:%S %Z")
    elapsed = format_uptime(time.time() - START_TIME)
    await message.reply_text(
        f"⏱ **Bot Uptime Status**\n\n"
        f"🟢 **Status:** `Online`\n"
        f"⏳ **Uptime:** `{elapsed}`\n"
        f"🕒 **Current Time:** `{now_ist}`"
    )


@app.on_message(filters.command("stats") & filters.private)
async def stats_command(client: Client, message: Message):
    if message.from_user.id not in ADMINS:
        return await message.reply_text("⛔ **You are not authorized to use this command.**")

    total_users = await users_col.count_documents({})
    all_posts = await posts_col.find({}).to_list(length=None)
    total_posts = len(all_posts)
    total_quality_links = sum(len(p.get("qualities", {})) for p in all_posts)
    elapsed = format_uptime(time.time() - START_TIME)

    await message.reply_text(
        f"📊 **Bot Statistics**\n\n"
        f"👤 **Total Users:** `{total_users}`\n"
        f"🎬 **Total Saved Posts:** `{total_posts}`\n"
        f"🔗 **Total Quality Links:** `{total_quality_links}`\n"
        f"⏳ **Uptime:** `{elapsed}`"
    )


@app.on_message(filters.command("posts") & filters.private)
async def list_posts_command(client: Client, message: Message):
    if message.from_user.id not in ADMINS:
        return await message.reply_text("⛔ **You are not authorized to use this command.**")

    posts = await posts_col.find({}).to_list(length=None)
    if not posts:
        return await message.reply_text("📭 **No saved posts found.** Use `/add` to create one.")

    bot_info = await client.get_me()
    header = f"📚 **Saved Posts ({len(posts)})**\n\n"
    chunks = []
    current_block = header

    for idx, post in enumerate(posts, start=1):
        pid = post.get("_id")
        title = post.get("title", "Untitled")
        audio = post.get("audio", "N/A")
        quals = ", ".join(post.get("qualities", {}).keys()) or "None"
        deep_link = f"https://t.me/{bot_info.username}?start=post_{pid}"

        entry = (
            f"**{idx}. {title}**\n"
            f"   • **ID:** `{pid}` | **Audio:** `{audio}`\n"
            f"   • **Qualities:** `{quals}`\n"
            f"   • **Link:** `{deep_link}`\n\n"
        )
        if len(current_block) + len(entry) > 3800:
            chunks.append(current_block)
            current_block = entry
        else:
            current_block += entry

    if current_block:
        chunks.append(current_block)

    for chunk in chunks:
        await message.reply_text(chunk, disable_web_page_preview=True)


@app.on_message(filters.command("add") & filters.private)
async def add_post_start(client: Client, message: Message):
    if message.from_user.id not in ADMINS:
        return await message.reply_text("⛔ **You are not authorized to use this command.**")

    admin_states[message.from_user.id] = {
        "mode": "ADD",
        "step": "TITLE",
        "title": "",
        "audio": "",
        "qualities": {},
        "current_q": None
    }
    await message.reply_text("📝 **Step 1:** Send the **Title** of the movie/series:\n\n*(Send /cancel anytime to abort)*")


@app.on_message(filters.command("edit") & filters.private)
async def edit_post_start(client: Client, message: Message):
    if message.from_user.id not in ADMINS:
        return await message.reply_text("⛔ **You are not authorized to use this command.**")

    if len(message.command) < 2:
        return await message.reply_text("⚠️ **Usage:** `/edit <post_id>`\n*(Example: `/edit a1b2c3d4`)*")

    post_id = message.command[1].replace("post_", "").strip()
    post = await posts_col.find_one({"_id": post_id})
    if not post:
        return await message.reply_text("❌ **Post ID not found.**")

    admin_states[message.from_user.id] = {
        "mode": "EDIT",
        "step": "MENU",
        "post_id": post_id,
        "current_q": None
    }

    added_str = ", ".join(post.get("qualities", {}).keys()) or "None"
    await message.reply_text(
        f"🛠 **Editing Post:** `{post_id}`\n"
        f"🎬 **Title:** `{post.get('title')}`\n"
        f"🔊 **Audio:** `{post.get('audio')}`\n"
        f"🎞 **Qualities:** `{added_str}`\n\n"
        f"Choose what you want to update:",
        reply_markup=get_edit_menu_keyboard(post_id, post.get("qualities", {}))
    )


@app.on_message(filters.command("cancel") & filters.private)
async def cancel_command(client: Client, message: Message):
    if message.from_user.id in admin_states:
        del admin_states[message.from_user.id]
        await message.reply_text("❌ **Action cancelled.**")


@app.on_message(filters.command("delete") & filters.private)
async def delete_post(client: Client, message: Message):
    if not message.from_user or message.from_user.id not in ADMINS:
        return await message.reply_text("⛔ **You are not authorized to use this command.**")

    if len(message.command) < 2:
        return await message.reply_text("⚠️ **Usage:** `/delete <post_id>`\n*(Example: `/delete a1b2c3d4`)*")

    raw_arg = message.command[1].strip()
    if "start=post_" in raw_arg:
        raw_arg = raw_arg.split("start=post_", 1)[1]
    post_id = raw_arg.replace("post_", "").strip().lower()

    res = await posts_col.delete_one({"_id": post_id})
    if res.deleted_count:
        await message.reply_text(f"✅ Post `{post_id}` deleted successfully.")
    else:
        await message.reply_text(f"❌ Post ID `{post_id}` not found. Check `/posts` for valid IDs.")

# ================= WIZARD TEXT INPUT HANDLER =================

@app.on_message(
    filters.text & filters.private & ~filters.command(
        ["start", "add", "edit", "delete", "posts", "stats", "uptime", "usage", "cancel"]
    )
)
async def wizard_text_handler(client: Client, message: Message):
    user_id = message.from_user.id
    if user_id not in admin_states:
        return

    state = admin_states[user_id]
    step = state["step"]

    # --- ADD MODE ---
    if state["mode"] == "ADD":
        if step == "TITLE":
            state["title"] = message.text.strip()
            state["step"] = "AUDIO"
            await message.reply_text("🔊 **Step 2:** Send the **Audio** details (e.g., `Telugu + Hindi + English`):")

        elif step == "AUDIO":
            state["audio"] = message.text.strip()
            state["step"] = "SELECT_QUALITY"
            await message.reply_text(
                f"🎬 **Title:** `{state['title']}`\n"
                f"🔊 **Audio:** `{state['audio']}`\n\n"
                f"👇 **Step 3:** Click a quality button below to attach your @{FILE_STORE_BOT} `genlink`:",
                reply_markup=get_add_quality_keyboard(state["qualities"])
            )

        elif step == "WAITING_LINK":
            link = normalize_genlink(message.text)
            q = state["current_q"]
            state["qualities"][q] = link
            state["step"] = "SELECT_QUALITY"
            state["current_q"] = None

            added_list = ", ".join(state["qualities"].keys())
            await message.reply_text(
                f"✅ **{q} link saved!**\n`{link}`\n\n"
                f"📌 **Added Qualities:** `{added_list}`\n\n"
                f"Select another quality or click **Done & Generate Link**:",
                reply_markup=get_add_quality_keyboard(state["qualities"]),
                disable_web_page_preview=True
            )

    # --- EDIT MODE ---
    elif state["mode"] == "EDIT":
        post_id = state["post_id"]

        if step == "EDIT_TITLE":
            new_title = message.text.strip()
            await posts_col.update_one({"_id": post_id}, {"$set": {"title": new_title}})
            state["step"] = "MENU"
            post = await posts_col.find_one({"_id": post_id})
            await message.reply_text(
                f"✅ **Title updated to:** `{new_title}`",
                reply_markup=get_edit_menu_keyboard(post_id, post.get("qualities", {}))
            )

        elif step == "EDIT_AUDIO":
            new_audio = message.text.strip()
            await posts_col.update_one({"_id": post_id}, {"$set": {"audio": new_audio}})
            state["step"] = "MENU"
            post = await posts_col.find_one({"_id": post_id})
            await message.reply_text(
                f"✅ **Audio updated to:** `{new_audio}`",
                reply_markup=get_edit_menu_keyboard(post_id, post.get("qualities", {}))
            )

        elif step == "EDIT_LINK":
            q = state["current_q"]
            link = normalize_genlink(message.text)
            await posts_col.update_one({"_id": post_id}, {"$set": {f"qualities.{q}": link}})
            state["step"] = "MENU"
            state["current_q"] = None
            post = await posts_col.find_one({"_id": post_id})
            await message.reply_text(
                f"✅ **{q} link updated!**\n`{link}`",
                reply_markup=get_edit_menu_keyboard(post_id, post.get("qualities", {})),
                disable_web_page_preview=True
            )


# ================= CALLBACK HANDLER =================

@app.on_callback_query()
async def callback_handler(client: Client, query: CallbackQuery):
    user_id = query.from_user.id
    data = query.data

    if data == "about_btn":
        await query.answer()
        return await query.message.edit_text(
            get_about_text(),
            reply_markup=get_about_keyboard(),
            disable_web_page_preview=True
        )

    if data == "home_btn":
        await query.answer()
        return await query.message.edit_text(
            build_start_text(query),
            reply_markup=get_start_keyboard(),
            disable_web_page_preview=True
        )

    if data == "close_btn":
        await query.answer()
        return await query.message.delete()

    if user_id not in admin_states:
        return await query.answer("⚠️ Session expired. Use /add or /edit again.", show_alert=True)

    state = admin_states[user_id]

    if data == "wizard_cancel":
        del admin_states[user_id]
        return await query.message.edit_text("✅ **Closed.**")

    # --- ADD CALLBACKS ---
    if data.startswith("add_q_"):
        q = data.replace("add_q_", "")
        state["current_q"] = q
        state["step"] = "WAITING_LINK"
        await query.message.edit_text(
            f"🔗 Send the **@{FILE_STORE_BOT} `genlink`** (or start code) for **{q}**:\n\n"
            f"*(Example: `https://t.me/{FILE_STORE_BOT}?start=xxxxx`)*"
        )

    elif data == "add_finish":
        if not state["qualities"]:
            return await query.answer("⚠️ Add at least one quality link first!", show_alert=True)

        post_id = uuid.uuid4().hex[:8]
        await posts_col.insert_one({
            "_id": post_id,
            "title": state["title"],
            "audio": state["audio"],
            "qualities": state["qualities"]
        })

        bot_info = await client.get_me()
        deep_link = f"https://t.me/{bot_info.username}?start=post_{post_id}"
        added_qualities = ", ".join(state["qualities"].keys())

        del admin_states[user_id]

        await query.message.edit_text(
            f"🎉 **Post Created Successfully!**\n\n"
            f"🎬 **Title:** `{state['title']}`\n"
            f"🔊 **Audio:** `{state['audio']}`\n"
            f"🎞 **Qualities:** `{added_qualities}`\n"
            f"🆔 **Post ID:** `{post_id}`\n\n"
            f"🔗 **Clickable Link:**\n`{deep_link}`\n\n"
            f"📋 **Channel Markdown:**\n`[{state['title']}]({deep_link})`",
            disable_web_page_preview=True
        )

    # --- EDIT CALLBACKS ---
    elif data.startswith("edit_title_"):
        state["step"] = "EDIT_TITLE"
        await query.message.edit_text("✏️ Send the **new Title**:")

    elif data.startswith("edit_audio_"):
        state["step"] = "EDIT_AUDIO"
        await query.message.edit_text("🔊 Send the **new Audio** details:")

    elif data.startswith("edit_q_"):
        parts = data.split("_")
        post_id = parts[2]
        q = parts[3]
        state["post_id"] = post_id
        state["current_q"] = q
        state["step"] = "EDIT_LINK"
        await query.message.edit_text(
            f"🔗 Send the **new @{FILE_STORE_BOT} `genlink`** for **{q}**:"
        )

    elif data.startswith("rem_q_"):
        parts = data.split("_")
        post_id = parts[2]
        q = parts[3]
        await posts_col.update_one({"_id": post_id}, {"$unset": {f"qualities.{q}": ""}})
        post = await posts_col.find_one({"_id": post_id})
        await query.answer(f"Removed {q}", show_alert=False)
        await query.message.edit_text(
            f"🛠 **Editing Post:** `{post_id}`\n"
            f"🎬 **Title:** `{post.get('title')}`\n"
            f"🔊 **Audio:** `{post.get('audio')}`\n\n"
            f"Choose another field or quality to update:",
            reply_markup=get_edit_menu_keyboard(post_id, post.get("qualities", {}))
        )


# ================= STARTUP =================
if __name__ == "__main__":
    Thread(target=run_flask, daemon=True).start()
    print("Starting Pyrogram Bot...")
    app.run()
