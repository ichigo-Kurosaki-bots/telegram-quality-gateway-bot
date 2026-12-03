import os
import uuid
import time
import shutil
import asyncio
from datetime import datetime
from threading import Thread
import aiohttp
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
TUTORIAL_CHANNEL = os.environ.get("TUTORIAL_CHANNEL", "Aero_Video_Tutorial").lstrip("@")
DEVELOPER_USERNAME = os.environ.get("DEVELOPER_USERNAME", "Mr_Mohammed_29").lstrip("@")
TUTORIAL_URL = os.environ.get("TUTORIAL_URL", f"https://t.me/{TUTORIAL_CHANNEL}/4").strip()
BUILD_VERSION = os.environ.get("BUILD_VERSION", "v1.7.4")
TIMEZONE = os.environ.get("TIMEZONE", "Asia/Kolkata")
PORT = int(os.environ.get("PORT", 8080))

START_TIME = time.time()
tz = pytz.timezone(TIMEZONE)

ANILIST_URL = "https://graphql.anilist.co"
JIKAN_SEARCH_URL = "https://api.jikan.moe/v4/anime"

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

SEASON_OPTIONS = [f"S{i:02d}" for i in range(1, 21)]
QUALITY_OPTIONS = ["𝟺𝟾𝟶ᴘ", "𝟽𝟸𝟶ᴘ", "𝟷𝟶𝟾𝟶ᴘ", "HDRɪᴘ", "𝟺ᴋ"]
COMBINED_QUALITY = "ᴄᴏᴍʙɪɴᴇᴅ"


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


async def play_fetching_animation(message: Message):
    """Shows 5 hexagons filling up over ~1 second, then deletes the status message."""
    loading_msg = await message.reply_text("**Fᴇᴛᴄʜɪɴɢ ʟɪɴᴋ\n      ⬡⬡⬡⬡⬡**")
    for filled in range(1, 6):
        bar = ("⬣" * filled) + ("⬡" * (5 - filled))
        try:
            await loading_msg.edit_text(f"Fetching anime\n      {bar}")
        except Exception:
            break
        await asyncio.sleep(0.18)
    try:
        await loading_msg.delete()
    except Exception:
        pass


async def fetch_official_anime_meta(title: str) -> dict:
    """Fetches official genre, rating, and year from AniList or Jikan."""
    clean_title = title.strip()
    meta = {
        "genre": "N/A",
        "rating": "N/A",
        "year": "N/A"
    }

    # 1. Official AniList GraphQL API
    anilist_query = """
    query ($search: String) {
      Media (search: $search, type: ANIME) {
        genres
        averageScore
        seasonYear
        startDate {
          year
        }
      }
    }
    """
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=8)) as session:
            async with session.post(
                ANILIST_URL,
                json={"query": anilist_query, "variables": {"search": clean_title}}
            ) as resp:
                if resp.status == 200:
                    payload = await resp.json()
                    media = (payload.get("data") or {}).get("Media")
                    if media:
                        genres = media.get("genres") or []
                        avg_score = media.get("averageScore")
                        year_val = media.get("seasonYear") or ((media.get("startDate") or {}).get("year"))

                        if genres:
                            meta["genre"] = ", ".join(genres[:4])
                        if avg_score is not None:
                            meta["rating"] = f"{avg_score / 10:.1f}/10"
                        if year_val:
                            meta["year"] = str(year_val)

                        if any(v != "N/A" for v in meta.values()):
                            return meta
    except Exception:
        pass

    # 2. Official Jikan (MyAnimeList) API fallback
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=8)) as session:
            async with session.get(
                JIKAN_SEARCH_URL,
                params={"q": clean_title, "limit": 1}
            ) as resp:
                if resp.status == 200:
                    payload = await resp.json()
                    results = payload.get("data") or []
                    if results:
                        item = results[0]
                        mal_genres = [g.get("name") for g in (item.get("genres") or []) if g.get("name")]
                        score = item.get("score")
                        year_val = item.get("year") or (((item.get("aired") or {}).get("prop") or {}).get("from") or {}).get("year")

                        if mal_genres and meta["genre"] == "N/A":
                            meta["genre"] = ", ".join(mal_genres[:4])
                        if score is not None and meta["rating"] == "N/A":
                            meta["rating"] = f"{float(score):.1f}/10"
                        if year_val and meta["year"] == "N/A":
                            meta["year"] = str(year_val)
    except Exception:
        pass

    return meta


def format_post_header(post: dict, season: str = None) -> str:
    title = post.get("title", "Unknown Title")
    audio = post.get("audio", "Unknown Audio")
    genre = post.get("genre", "N/A")
    rating = post.get("rating", "N/A")
    year = post.get("year", "N/A")

    lines = [
        f"**◍ Tɪᴛʟᴇ :** `{title}`",
        f"**◍ Aᴜᴅɪᴏ :** `{audio}`",
        f"**◍ Gᴇɴʀᴇ :** `{genre}`",
        f"**◍ Rᴀᴛɪɴɢ :** `{rating}`",
        f"**◍ Yᴇᴀʀ :** `{year}`",
    ]
    if season:
        lines.append(f"**Sᴇᴀsᴏɴ :** `{season}`")
    return "\n\n".join(lines)


def normalize_genlink(raw_input: str) -> str:
    """Accepts any full URL (including shorteners like shrtfly/shrtslug or t.me) or a raw start payload."""
    val = raw_input.strip()
    if val.startswith(("https://", "http://")):
        return val
    if val.startswith("telegram.me/"):
        return f"https://{val}"
    payload = val.lstrip("/")
    if payload.startswith("?start="):
        payload = payload.replace("?start=", "", 1)
    return f"https://t.me/{FILE_STORE_BOT}?start={payload}"


def get_combined_map(entry) -> dict:
    """Normalizes combined data (dict of {quality: link} or legacy string URL)."""
    if isinstance(entry, dict):
        return {k: v for k, v in entry.items() if v}
    if isinstance(entry, str) and entry:
        return {QUALITY_OPTIONS[1]: entry}
    return {}


def has_any_links(season_data) -> bool:
    if not isinstance(season_data, dict):
        return False
    for k, v in season_data.items():
        if k == COMBINED_QUALITY:
            if bool(get_combined_map(v)):
                return True
        elif v:
            return True
    return False


def count_season_links(season_data) -> int:
    if not isinstance(season_data, dict):
        return 0
    total = 0
    for k, v in season_data.items():
        if k == COMBINED_QUALITY:
            total += len(get_combined_map(v))
        elif v:
            total += 1
    return total


def count_total_links(post: dict) -> int:
    seasons = post.get("seasons", {})
    if isinstance(seasons, dict) and seasons:
        return sum(count_season_links(s_data) for s_data in seasons.values())
    return len(post.get("qualities", {}))


def get_sorted_seasons(seasons_dict: dict) -> list:
    def sort_key(s):
        if s in SEASON_OPTIONS:
            return (0, SEASON_OPTIONS.index(s), s)
        return (1, 0, s)
    return sorted(seasons_dict.keys(), key=sort_key)


def build_start_text(message_or_user) -> str:
    user = message_or_user.from_user if hasattr(message_or_user, "from_user") else message_or_user
    username = f"@{user.username}" if user and user.username else (user.first_name if user else "User")
    text = f"Hello {username}\n\n**Welcome To Aero Gateway Bot**\n\n**Im Loyal To My Owner**"
    if user and user.id in ADMINS:
        text += (
            "\n\n🛠 **Admin Commands:**\n"
            "• `/add` - Create a new quality/season post\n"
            "• `/edit <post_id>` - Edit title, audio, seasons, or links\n"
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
        f"**○ Mᴀᴅᴇ Fᴏʀ : @{MADE_FOR_BOT}**\n"
        f"**○ Lɪʙʀᴀʀʏ : Pʏʀᴏɢʀᴀᴍ**\n"
        f"**○ Lᴀɴɢᴜᴀɢᴇ : Pʏᴛʜᴏɴ 𝟹**\n"
        f"**○ ᴜᴘᴅᴀᴛᴇs : [Aero Unity](https://t.me/{UPDATES_CHANNEL})**\n"
        f"**○ Dᴇᴠᴇʟᴏᴘᴇʀ : [Mohammed](https://t.me/{DEVELOPER_USERNAME})**\n"
        f"**○ Bᴜɪʟᴅ Vᴇʀsɪᴏɴ : {BUILD_VERSION}**"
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
    links_stored = sum(count_total_links(p) for p in all_posts)

    ram_text = f"{format_bytes(mem.used)} / {format_bytes(mem.total)} ({mem.percent}%)"
    space_text = f"{format_bytes(disk.used)} / {format_bytes(disk.total)} ({(disk.used / disk.total) * 100:.1f}%)"

    return (
        f"**● Cpu** : {cpu_percent}%\n"
        f"**● Ram** : {ram_text}\n"
        f"**● Space** : {space_text}\n"
        f"**● Links stored** : {links_stored}\n"
        f"**● Users** : {total_users}\n"
        f"**● Status : operational 100 %**"
    )


def get_add_season_keyboard(seasons_data: dict):
    buttons = []
    row = []
    for s in SEASON_OPTIONS:
        has_links = has_any_links(seasons_data.get(s))
        label = f"✅ {s}" if has_links else f"➕ {s}"
        row.append(InlineKeyboardButton(label, callback_data=f"add_s_{s}"))
        if len(row) == 4:
            buttons.append(row)
            row = []
    if row:
        buttons.append(row)

    custom_seasons = [s for s in get_sorted_seasons(seasons_data) if s not in SEASON_OPTIONS]
    if custom_seasons:
        c_row = []
        for s in custom_seasons:
            c_row.append(InlineKeyboardButton(f"✅ {s}", callback_data=f"add_s_{s}"))
            if len(c_row) == 3:
                buttons.append(c_row)
                c_row = []
        if c_row:
            buttons.append(c_row)

    if any(has_any_links(q_map) for q_map in seasons_data.values()):
        buttons.append([InlineKeyboardButton("🚀 Done & Generate Link", callback_data="add_finish")])
    buttons.append([InlineKeyboardButton("❌ Cancel", callback_data="wizard_cancel")])
    return InlineKeyboardMarkup(buttons)


def get_add_quality_keyboard(season: str, added_qualities: dict):
    comb_map = get_combined_map(added_qualities.get(COMBINED_QUALITY))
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

    comb_label = f"✅ {COMBINED_QUALITY} ({len(comb_map)})" if comb_map else f"➕ {COMBINED_QUALITY}"
    buttons.append([InlineKeyboardButton(comb_label, callback_data="add_comb_menu")])

    buttons.append([InlineKeyboardButton("⬅️ Back to Seasons", callback_data="add_back_seasons")])
    buttons.append([InlineKeyboardButton("❌ Cancel", callback_data="wizard_cancel")])
    return InlineKeyboardMarkup(buttons)


def get_add_combined_quality_keyboard(comb_map: dict):
    buttons = []
    row = []
    for q in QUALITY_OPTIONS:
        label = f"✅ {q}" if q in comb_map else f"➕ {q}"
        row.append(InlineKeyboardButton(label, callback_data=f"add_cq_{q}"))
        if len(row) == 3:
            buttons.append(row)
            row = []
    if row:
        buttons.append(row)

    buttons.append([InlineKeyboardButton("⬅️ Back to Qualities", callback_data="add_back_qualities")])
    buttons.append([InlineKeyboardButton("❌ Cancel", callback_data="wizard_cancel")])
    return InlineKeyboardMarkup(buttons)


def get_edit_seasons_keyboard(post_id: str, seasons_data: dict):
    buttons = [
        [
            InlineKeyboardButton("✏️ Edit Title", callback_data=f"edit_title_{post_id}"),
            InlineKeyboardButton("🔊 Edit Audio", callback_data=f"edit_audio_{post_id}")
        ]
    ]
    row = []
    for s in SEASON_OPTIONS:
        has_links = has_any_links(seasons_data.get(s))
        label = f"✅ {s}" if has_links else f"➕ {s}"
        row.append(InlineKeyboardButton(label, callback_data=f"edit_s_{post_id}_{s}"))
        if len(row) == 4:
            buttons.append(row)
            row = []
    if row:
        buttons.append(row)

    active_seasons = get_sorted_seasons(seasons_data)
    if active_seasons:
        rem_row = []
        for s in active_seasons:
            rem_row.append(InlineKeyboardButton(f"🗑 {s}", callback_data=f"rem_s_{post_id}_{s}"))
            if len(rem_row) == 4:
                buttons.append(rem_row)
                rem_row = []
        if rem_row:
            buttons.append(rem_row)

    buttons.append([InlineKeyboardButton("✅ Done Editing", callback_data="wizard_cancel")])
    return InlineKeyboardMarkup(buttons)


def get_edit_season_qualities_keyboard(post_id: str, season: str, qualities: dict):
    comb_map = get_combined_map(qualities.get(COMBINED_QUALITY))
    buttons = []
    row = []
    for q in QUALITY_OPTIONS:
        status = "✅" if q in qualities else "➕"
        row.append(InlineKeyboardButton(f"{status} {q}", callback_data=f"edit_sq_{post_id}_{season}_{q}"))
        if len(row) == 3:
            buttons.append(row)
            row = []
    if row:
        buttons.append(row)

    comb_status = f"✅ ({len(comb_map)})" if comb_map else "➕"
    buttons.append([InlineKeyboardButton(f"{comb_status} {COMBINED_QUALITY}", callback_data=f"edit_comb_menu_{post_id}_{season}")])

    rem_row = []
    for q in QUALITY_OPTIONS:
        if q in qualities:
            rem_row.append(InlineKeyboardButton(f"🗑 {q}", callback_data=f"rem_sq_{post_id}_{season}_{q}"))
            if len(rem_row) == 3:
                buttons.append(rem_row)
                rem_row = []
    if comb_map:
        rem_row.append(InlineKeyboardButton(f"🗑 {COMBINED_QUALITY}", callback_data=f"rem_sq_{post_id}_{season}_{COMBINED_QUALITY}"))
    if rem_row:
        buttons.append(rem_row)

    buttons.append([InlineKeyboardButton("⬅️ Back to Post Menu", callback_data=f"edit_back_{post_id}")])
    return InlineKeyboardMarkup(buttons)


def get_edit_combined_qualities_keyboard(post_id: str, season: str, comb_map: dict):
    buttons = []
    row = []
    for q in QUALITY_OPTIONS:
        status = "✅" if q in comb_map else "➕"
        row.append(InlineKeyboardButton(f"{status} {q}", callback_data=f"edit_csq_{post_id}_{season}_{q}"))
        if len(row) == 3:
            buttons.append(row)
            row = []
    if row:
        buttons.append(row)

    rem_row = []
    for q in QUALITY_OPTIONS:
        if q in comb_map:
            rem_row.append(InlineKeyboardButton(f"🗑 {q}", callback_data=f"rem_csq_{post_id}_{season}_{q}"))
            if len(rem_row) == 3:
                buttons.append(rem_row)
                rem_row = []
    if rem_row:
        buttons.append(rem_row)

    buttons.append([InlineKeyboardButton("⬅️ Back to Season", callback_data=f"edit_s_{post_id}_{season}")])
    return InlineKeyboardMarkup(buttons)


def build_user_seasons_keyboard(post_id: str, seasons_dict: dict) -> InlineKeyboardMarkup:
    buttons = []
    row = []
    for s in get_sorted_seasons(seasons_dict):
        if has_any_links(seasons_dict.get(s)):
            row.append(InlineKeyboardButton(f"• {s} •", callback_data=f"view_s_{post_id}_{s}"))
            if len(row) == 3:
                buttons.append(row)
                row = []
    if row:
        buttons.append(row)

    buttons.append([
        InlineKeyboardButton("• ᴜᴘᴅᴀᴛᴇs •", url=f"https://t.me/{UPDATES_CHANNEL}"),
        InlineKeyboardButton("• sᴜᴘᴘᴏʀᴛ •", url=f"https://t.me/{SUPPORT_GROUP}")
    ])
    return InlineKeyboardMarkup(buttons)


def build_user_qualities_keyboard(post_id: str, season: str, qualities: dict) -> InlineKeyboardMarkup:
    buttons = []
    row = []
    for q in QUALITY_OPTIONS:
        if q in qualities and qualities[q]:
            row.append(InlineKeyboardButton(f"• {q} •", url=qualities[q]))
            if len(row) == 2:
                buttons.append(row)
                row = []
    for q, link in qualities.items():
        if q not in QUALITY_OPTIONS and q != COMBINED_QUALITY and link:
            row.append(InlineKeyboardButton(f"• {q} •", url=link))
            if len(row) == 2:
                buttons.append(row)
                row = []
    if row:
        buttons.append(row)

    comb_map = get_combined_map(qualities.get(COMBINED_QUALITY))
    if comb_map:
        buttons.append([InlineKeyboardButton(f"• {COMBINED_QUALITY} •", callback_data=f"view_comb_{post_id}_{season}")])

    if TUTORIAL_URL:
        buttons.append([InlineKeyboardButton("• ᴡᴀᴛᴄʜ ᴛᴜᴛᴏʀɪᴀʟ •", url=TUTORIAL_URL)])

    buttons.append([InlineKeyboardButton("⬅️ Back to Seasons", callback_data=f"view_back_{post_id}")])
    buttons.append([
        InlineKeyboardButton("• ᴜᴘᴅᴀᴛᴇs •", url=f"https://t.me/{UPDATES_CHANNEL}"),
        InlineKeyboardButton("• sᴜᴘᴘᴏʀᴛ •", url=f"https://t.me/{SUPPORT_GROUP}")
    ])
    return InlineKeyboardMarkup(buttons)


def build_user_combined_qualities_keyboard(post_id: str, season: str, comb_map: dict) -> InlineKeyboardMarkup:
    buttons = []
    row = []
    for q in QUALITY_OPTIONS:
        if q in comb_map and comb_map[q]:
            row.append(InlineKeyboardButton(f"• {q} •", url=comb_map[q]))
            if len(row) == 2:
                buttons.append(row)
                row = []
    for q, link in comb_map.items():
        if q not in QUALITY_OPTIONS and link:
            row.append(InlineKeyboardButton(f"• {q} •", url=link))
            if len(row) == 2:
                buttons.append(row)
                row = []
    if row:
        buttons.append(row)

    if TUTORIAL_URL:
        buttons.append([InlineKeyboardButton("• ᴡᴀᴛᴄʜ ᴛᴜᴛᴏʀɪᴀʟ •", url=TUTORIAL_URL)])

    buttons.append([InlineKeyboardButton("⬅️ Back to Qualities", callback_data=f"view_s_{post_id}_{season}")])
    buttons.append([
        InlineKeyboardButton("• ᴜᴘᴅᴀᴛᴇs •", url=f"https://t.me/{UPDATES_CHANNEL}"),
        InlineKeyboardButton("• sᴜᴘᴘᴏʀᴛ •", url=f"https://t.me/{SUPPORT_GROUP}")
    ])
    return InlineKeyboardMarkup(buttons)


# ================= COMMANDS =================

@app.on_message(filters.command("start") & filters.private)
async def start_handler(client: Client, message: Message):
    user_id = message.from_user.id
    await users_col.update_one({"_id": user_id}, {"$set": {"_id": user_id}}, upsert=True)

    if len(message.command) > 1 and message.command[1].startswith("post_"):
        await play_fetching_animation(message)

        post_id = message.command[1].replace("post_", "", 1)
        post = await posts_col.find_one({"_id": post_id})

        if not post:
            return await message.reply_text("❌ **Invalid or expired link!**")

        # Backfill missing metadata from official API if needed
        missing_fields = [k for k in ("genre", "rating", "year") if k not in post]
        if missing_fields:
            meta = await fetch_official_anime_meta(post.get("title", ""))
            update_doc = {}
            for k in missing_fields:
                post[k] = meta.get(k, "N/A")
                update_doc[k] = post[k]
            if update_doc:
                await posts_col.update_one({"_id": post_id}, {"$set": update_doc})

        seasons_dict = post.get("seasons", {})
        if not seasons_dict and post.get("qualities"):
            seasons_dict = {"S01": post["qualities"]}

        active_seasons = [s for s in get_sorted_seasons(seasons_dict) if has_any_links(seasons_dict.get(s))]
        if not active_seasons:
            return await message.reply_text("❌ **No quality links available yet for this post.**")

        caption = f"{format_post_header(post)}\n\n👇 **Select a season below:**"
        return await message.reply_text(
            caption,
            reply_markup=build_user_seasons_keyboard(post_id, seasons_dict),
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
    total_quality_links = sum(count_total_links(p) for p in all_posts)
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
        genre = post.get("genre", "N/A")
        rating = post.get("rating", "N/A")
        year = post.get("year", "N/A")
        seasons_dict = post.get("seasons", {})
        if not seasons_dict and post.get("qualities"):
            seasons_dict = {"S01": post["qualities"]}

        season_parts = []
        for s in get_sorted_seasons(seasons_dict):
            q_map = seasons_dict[s] if isinstance(seasons_dict[s], dict) else {}
            labels = []
            for k, v in q_map.items():
                if k == COMBINED_QUALITY:
                    c_keys = ", ".join(get_combined_map(v).keys())
                    labels.append(f"{k}({c_keys})" if c_keys else k)
                elif v:
                    labels.append(k)
            q_list = ", ".join(labels)
            season_parts.append(f"{s} [{q_list}]" if q_list else s)
        seasons_summary = " | ".join(season_parts) or "None"
        deep_link = f"https://t.me/{bot_info.username}?start=post_{pid}"

        entry = (
            f"**{idx}. {title}**\n"
            f"   • **ID:** `{pid}` | **Audio:** `{audio}`\n"
            f"   • **Genre:** `{genre}` | **Rating:** `{rating}`\n"
            f"   • **Year:** `{year}`\n"
            f"   • **Seasons:** `{seasons_summary}`\n"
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
        "genre": "N/A",
        "rating": "N/A",
        "year": "N/A",
        "seasons": {},
        "current_season": None,
        "current_q": None,
        "is_combined": False
    }
    await message.reply_text("📝 **Step 1:** Send the **Title** of the anime/movie/series:\n\n*(Send /cancel anytime to abort)*")


@app.on_message(filters.command("edit") & filters.private)
async def edit_post_start(client: Client, message: Message):
    if message.from_user.id not in ADMINS:
        return await message.reply_text("⛔ **You are not authorized to use this command.**")

    if len(message.command) < 2:
        return await message.reply_text("⚠️ **Usage:** `/edit <post_id>`\n*(Example: `/edit a1b2c3d4`)*")

    post_id = message.command[1].replace("post_", "").strip().lower()
    post = await posts_col.find_one({"_id": post_id})
    if not post:
        return await message.reply_text("❌ **Post ID not found.**")

    seasons_data = post.get("seasons", {})
    if not seasons_data and post.get("qualities"):
        seasons_data = {"S01": post["qualities"]}

    admin_states[message.from_user.id] = {
        "mode": "EDIT",
        "step": "MENU",
        "post_id": post_id,
        "current_season": None,
        "current_q": None,
        "is_combined": False
    }

    added_seasons = ", ".join(get_sorted_seasons(seasons_data)) or "None"
    await message.reply_text(
        f"🛠 **Editing Post:** `{post_id}`\n"
        f"🎬 **Title:** `{post.get('title')}`\n"
        f"🔊 **Audio:** `{post.get('audio')}`\n"
        f"🎭 **Genre:** `{post.get('genre', 'N/A')}`\n"
        f"⭐ **Rating:** `{post.get('rating', 'N/A')}`\n"
        f"📅 **Year:** `{post.get('year', 'N/A')}`\n"
        f"📺 **Seasons:** `{added_seasons}`\n\n"
        f"Choose what you want to update:",
        reply_markup=get_edit_seasons_keyboard(post_id, seasons_data)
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
            await message.reply_text("🔊 **Step 2:** Send the **Audio** details (e.g., `Hindi, Tamil, Telugu, English`):")

        elif step == "AUDIO":
            state["audio"] = message.text.strip()
            fetching_msg = await message.reply_text("🔎 Fetching official genre, rating & year...")
            meta = await fetch_official_anime_meta(state["title"])
            state["genre"] = meta["genre"]
            state["rating"] = meta["rating"]
            state["year"] = meta["year"]
            state["step"] = "SELECT_SEASON"

            await fetching_msg.edit_text(
                f"🎬 **Title:** `{state['title']}`\n"
                f"🔊 **Audio:** `{state['audio']}`\n"
                f"🎭 **Genre:** `{state['genre']}`\n"
                f"⭐ **Rating:** `{state['rating']}`\n"
                f"📅 **Year:** `{state['year']}`\n\n"
                f"👇 **Step 3:** Select a season (`S01`–`S20`) below or type a custom season name:",
                reply_markup=get_add_season_keyboard(state["seasons"])
            )

        elif step == "SELECT_SEASON":
            custom_season = message.text.strip()
            if not custom_season:
                return
            state["current_season"] = custom_season
            state["seasons"].setdefault(custom_season, {})
            state["step"] = "SELECT_QUALITY"
            await message.reply_text(
                f"🎬 **Title:** `{state['title']}`\n"
                f"🔊 **Audio:** `{state['audio']}`\n"
                f"🎭 **Genre:** `{state['genre']}` | ⭐ **Rating:** `{state['rating']}`\n"
                f"📅 **Year:** `{state['year']}`\n"
                f"📺 **Season:** `{custom_season}`\n\n"
                f"👇 Select a quality to add your link (short link or @{FILE_STORE_BOT} `genlink`):",
                reply_markup=get_add_quality_keyboard(custom_season, state["seasons"][custom_season])
            )

        elif step == "WAITING_LINK":
            link = normalize_genlink(message.text)
            season = state["current_season"]
            q = state["current_q"]
            is_combined = state.get("is_combined", False)
            state["seasons"].setdefault(season, {})

            if is_combined:
                comb_map = get_combined_map(state["seasons"][season].get(COMBINED_QUALITY))
                comb_map[q] = link
                state["seasons"][season][COMBINED_QUALITY] = comb_map
                state["step"] = "SELECT_COMBINED_QUALITY"
                state["current_q"] = None
                added_list = ", ".join(comb_map.keys())
                await message.reply_text(
                    f"✅ **{season} • {COMBINED_QUALITY} ({q}) link saved!**\n`{link}`\n\n"
                    f"📌 **Added {COMBINED_QUALITY} Qualities in {season}:** `{added_list}`\n\n"
                    f"Add another quality for `{COMBINED_QUALITY}` or go back:",
                    reply_markup=get_add_combined_quality_keyboard(comb_map),
                    disable_web_page_preview=True
                )
            else:
                state["seasons"][season][q] = link
                state["step"] = "SELECT_QUALITY"
                state["current_q"] = None
                added_list = ", ".join(k for k in state["seasons"][season].keys() if k != COMBINED_QUALITY)
                await message.reply_text(
                    f"✅ **{season} • {q} link saved!**\n`{link}`\n\n"
                    f"📌 **Added Qualities in {season}:** `{added_list}`\n\n"
                    f"Add another quality for `{season}` or go back to seasons:",
                    reply_markup=get_add_quality_keyboard(season, state["seasons"][season]),
                    disable_web_page_preview=True
                )

    # --- EDIT MODE ---
    elif state["mode"] == "EDIT":
        post_id = state["post_id"]

        if step == "EDIT_TITLE":
            new_title = message.text.strip()
            meta = await fetch_official_anime_meta(new_title)
            await posts_col.update_one(
                {"_id": post_id},
                {
                    "$set": {
                        "title": new_title,
                        "genre": meta["genre"],
                        "rating": meta["rating"],
                        "year": meta["year"]
                    }
                }
            )
            state["step"] = "MENU"
            post = await posts_col.find_one({"_id": post_id})
            seasons_data = post.get("seasons", {})
            await message.reply_text(
                f"✅ **Title updated to:** `{new_title}`\n"
                f"🎭 **Genre:** `{meta['genre']}` | ⭐ **Rating:** `{meta['rating']}`\n"
                f"📅 **Year:** `{meta['year']}`",
                reply_markup=get_edit_seasons_keyboard(post_id, seasons_data)
            )

        elif step == "EDIT_AUDIO":
            new_audio = message.text.strip()
            await posts_col.update_one({"_id": post_id}, {"$set": {"audio": new_audio}})
            state["step"] = "MENU"
            post = await posts_col.find_one({"_id": post_id})
            seasons_data = post.get("seasons", {})
            await message.reply_text(
                f"✅ **Audio updated to:** `{new_audio}`",
                reply_markup=get_edit_seasons_keyboard(post_id, seasons_data)
            )

        elif step == "EDIT_LINK":
            season = state["current_season"]
            q = state["current_q"]
            is_combined = state.get("is_combined", False)
            link = normalize_genlink(message.text)

            if is_combined:
                post = await posts_col.find_one({"_id": post_id})
                s_map = (post or {}).get("seasons", {}).get(season, {})
                comb_map = get_combined_map(s_map.get(COMBINED_QUALITY))
                comb_map[q] = link
                await posts_col.update_one(
                    {"_id": post_id},
                    {"$set": {f"seasons.{season}.{COMBINED_QUALITY}": comb_map}}
                )
                state["step"] = "COMBINED_MENU"
                state["current_q"] = None
                state["is_combined"] = False
                await message.reply_text(
                    f"✅ **{season} • {COMBINED_QUALITY} ({q}) link updated!**\n`{link}`",
                    reply_markup=get_edit_combined_qualities_keyboard(post_id, season, comb_map),
                    disable_web_page_preview=True
                )
            else:
                await posts_col.update_one(
                    {"_id": post_id},
                    {"$set": {f"seasons.{season}.{q}": link}}
                )
                state["step"] = "SEASON_MENU"
                state["current_q"] = None
                post = await posts_col.find_one({"_id": post_id})
                q_map = post.get("seasons", {}).get(season, {})
                await message.reply_text(
                    f"✅ **{season} • {q} link updated!**\n`{link}`",
                    reply_markup=get_edit_season_qualities_keyboard(post_id, season, q_map),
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

    # --- USER SEASON / QUALITY / COMBINED NAVIGATION ---
    if data.startswith("view_s_"):
        payload = data.removeprefix("view_s_")
        post_id, season = payload.split("_", 1)
        post = await posts_col.find_one({"_id": post_id})
        if not post:
            return await query.answer("❌ Post not found.", show_alert=True)

        seasons_dict = post.get("seasons", {})
        if not seasons_dict and post.get("qualities"):
            seasons_dict = {"S01": post["qualities"]}

        qualities = seasons_dict.get(season, {})
        if not has_any_links(qualities):
            return await query.answer("❌ No links for this season.", show_alert=True)

        await query.answer()
        caption = f"{format_post_header(post, season=season)}\n\n👇 **Select your preferred quality below:**"
        return await query.message.edit_text(
            caption,
            reply_markup=build_user_qualities_keyboard(post_id, season, qualities),
            disable_web_page_preview=True
        )

    if data.startswith("view_comb_"):
        payload = data.removeprefix("view_comb_")
        post_id, season = payload.split("_", 1)
        post = await posts_col.find_one({"_id": post_id})
        if not post:
            return await query.answer("❌ Post not found.", show_alert=True)

        seasons_dict = post.get("seasons", {})
        if not seasons_dict and post.get("qualities"):
            seasons_dict = {"S01": post["qualities"]}

        qualities = seasons_dict.get(season, {})
        comb_map = get_combined_map(qualities.get(COMBINED_QUALITY))
        if not comb_map:
            return await query.answer("❌ No combined quality links available.", show_alert=True)

        await query.answer()
        caption = f"{format_post_header(post, season=season)}\n\n👇 **Select a {COMBINED_QUALITY} quality below:**"
        return await query.message.edit_text(
            caption,
            reply_markup=build_user_combined_qualities_keyboard(post_id, season, comb_map),
            disable_web_page_preview=True
        )

    if data.startswith("view_back_"):
        post_id = data.removeprefix("view_back_")
        post = await posts_col.find_one({"_id": post_id})
        if not post:
            return await query.answer("❌ Post not found.", show_alert=True)

        seasons_dict = post.get("seasons", {})
        if not seasons_dict and post.get("qualities"):
            seasons_dict = {"S01": post["qualities"]}

        await query.answer()
        caption = f"{format_post_header(post)}\n\n👇 **Select a season below:**"
        return await query.message.edit_text(
            caption,
            reply_markup=build_user_seasons_keyboard(post_id, seasons_dict),
            disable_web_page_preview=True
        )

    # --- ADMIN WIZARD CALLBACKS ---
    if user_id not in admin_states:
        return await query.answer("⚠️ Session expired. Use /add or /edit again.", show_alert=True)

    state = admin_states[user_id]

    if data == "wizard_cancel":
        del admin_states[user_id]
        return await query.message.edit_text("✅ **Closed.**")

    # --- ADD CALLBACKS ---
    if data.startswith("add_s_"):
        season = data.removeprefix("add_s_")
        state["current_season"] = season
        state["current_q"] = None
        state["is_combined"] = False
        state["seasons"].setdefault(season, {})
        state["step"] = "SELECT_QUALITY"
        await query.answer()
        await query.message.edit_text(
            f"🎬 **Title:** `{state['title']}`\n"
            f"🔊 **Audio:** `{state['audio']}`\n"
            f"🎭 **Genre:** `{state['genre']}` | ⭐ **Rating:** `{state['rating']}`\n"
            f"📅 **Year:** `{state['year']}`\n"
            f"📺 **Season:** `{season}`\n\n"
            f"👇 Select a quality button to attach your link (short link or @{FILE_STORE_BOT} `genlink`):",
            reply_markup=get_add_quality_keyboard(season, state["seasons"][season])
        )

    elif data == "add_comb_menu":
        season = state.get("current_season")
        if not season:
            return await query.answer("⚠️ Select a season first.", show_alert=True)
        state["seasons"].setdefault(season, {})
        comb_map = get_combined_map(state["seasons"][season].get(COMBINED_QUALITY))
        state["step"] = "SELECT_COMBINED_QUALITY"
        state["current_q"] = None
        state["is_combined"] = True
        await query.answer()
        await query.message.edit_text(
            f"🎬 **Title:** `{state['title']}`\n"
            f"📺 **Season:** `{season}` | 📦 **{COMBINED_QUALITY}**\n\n"
            f"👇 Select a quality for **{COMBINED_QUALITY}**:",
            reply_markup=get_add_combined_quality_keyboard(comb_map)
        )

    elif data == "add_back_qualities":
        season = state.get("current_season")
        if not season:
            return await query.answer("⚠️ Select a season first.", show_alert=True)
        state["current_q"] = None
        state["is_combined"] = False
        state["step"] = "SELECT_QUALITY"
        await query.answer()
        await query.message.edit_text(
            f"🎬 **Title:** `{state['title']}`\n"
            f"🔊 **Audio:** `{state['audio']}`\n"
            f"🎭 **Genre:** `{state['genre']}` | ⭐ **Rating:** `{state['rating']}`\n"
            f"📅 **Year:** `{state['year']}`\n"
            f"📺 **Season:** `{season}`\n\n"
            f"👇 Select a quality button to attach your link (short link or @{FILE_STORE_BOT} `genlink`):",
            reply_markup=get_add_quality_keyboard(season, state["seasons"].get(season, {}))
        )

    elif data == "add_back_seasons":
        state["current_season"] = None
        state["current_q"] = None
        state["is_combined"] = False
        state["step"] = "SELECT_SEASON"
        await query.answer()
        await query.message.edit_text(
            f"🎬 **Title:** `{state['title']}`\n"
            f"🔊 **Audio:** `{state['audio']}`\n"
            f"🎭 **Genre:** `{state['genre']}` | ⭐ **Rating:** `{state['rating']}`\n"
            f"📅 **Year:** `{state['year']}`\n\n"
            f"👇 Select another season (`S01`–`S20`) or click **Done & Generate Link**:",
            reply_markup=get_add_season_keyboard(state["seasons"])
        )

    elif data.startswith("add_cq_"):
        q = data.removeprefix("add_cq_")
        season = state.get("current_season")
        if not season:
            return await query.answer("⚠️ Select a season first.", show_alert=True)
        state["current_q"] = q
        state["is_combined"] = True
        state["step"] = "WAITING_LINK"
        await query.answer()
        await query.message.edit_text(
            f"📺 **Season:** `{season}` | 📦 **{COMBINED_QUALITY}** | 🎞 **Quality:** `{q}`\n\n"
            f"🔗 Send the **short link** (e.g. `https://shrtslug.biz/99YtQ`) or **@{FILE_STORE_BOT} `genlink`** for **{season} {COMBINED_QUALITY} {q}**:"
        )

    elif data.startswith("add_q_"):
        q = data.removeprefix("add_q_")
        season = state.get("current_season")
        if not season:
            return await query.answer("⚠️ Select a season first.", show_alert=True)
        state["current_q"] = q
        state["is_combined"] = False
        state["step"] = "WAITING_LINK"
        await query.answer()
        await query.message.edit_text(
            f"📺 **Season:** `{season}` | 🎞 **Quality:** `{q}`\n\n"
            f"🔗 Send the **short link** (e.g. `https://shrtslug.biz/99YtQ`) or **@{FILE_STORE_BOT} `genlink`** for **{season} {q}**:"
        )

    elif data == "add_finish":
        cleaned_seasons = {}
        for s, q_map in state["seasons"].items():
            if not isinstance(q_map, dict):
                continue
            cleaned_q = {}
            for k, v in q_map.items():
                if k == COMBINED_QUALITY:
                    c_map = get_combined_map(v)
                    if c_map:
                        cleaned_q[k] = c_map
                elif v:
                    cleaned_q[k] = v
            if cleaned_q:
                cleaned_seasons[s] = cleaned_q

        if not cleaned_seasons:
            return await query.answer("⚠️ Add at least one season with a quality link first!", show_alert=True)

        post_id = uuid.uuid4().hex[:8]
        await posts_col.insert_one({
            "_id": post_id,
            "title": state["title"],
            "audio": state["audio"],
            "genre": state.get("genre", "N/A"),
            "rating": state.get("rating", "N/A"),
            "year": state.get("year", "N/A"),
            "seasons": cleaned_seasons
        })

        bot_info = await client.get_me()
        deep_link = f"https://t.me/{bot_info.username}?start=post_{post_id}"
        added_seasons_str = ", ".join(get_sorted_seasons(cleaned_seasons))

        del admin_states[user_id]

        await query.message.edit_text(
            f"🎉 **Post Created Successfully!**\n\n"
            f"🎬 **Title:** `{state['title']}`\n"
            f"🔊 **Audio:** `{state['audio']}`\n"
            f"🎭 **Genre:** `{state.get('genre', 'N/A')}`\n"
            f"⭐ **Rating:** `{state.get('rating', 'N/A')}`\n"
            f"📅 **Year:** `{state.get('year', 'N/A')}`\n"
            f"📺 **Seasons:** `{added_seasons_str}`\n"
            f"🆔 **Post ID:** `{post_id}`\n\n"
            f"🔗 **Clickable Link:**\n`{deep_link}`\n\n"
            f"📋 **Channel Markdown:**\n`[{state['title']}]({deep_link})`",
            disable_web_page_preview=True
        )

    # --- EDIT CALLBACKS ---
    elif data.startswith("edit_title_"):
        state["step"] = "EDIT_TITLE"
        await query.answer()
        await query.message.edit_text("✏️ Send the **new Title**:")

    elif data.startswith("edit_audio_"):
        state["step"] = "EDIT_AUDIO"
        await query.answer()
        await query.message.edit_text("🔊 Send the **new Audio** details:")

    elif data.startswith("edit_s_"):
        payload = data.removeprefix("edit_s_")
        post_id, season = payload.split("_", 1)
        post = await posts_col.find_one({"_id": post_id})
        if not post:
            return await query.answer("❌ Post not found.", show_alert=True)
        seasons_data = post.get("seasons", {})
        q_map = seasons_data.get(season, {})
        state["current_season"] = season
        state["current_q"] = None
        state["is_combined"] = False
        state["step"] = "SEASON_MENU"
        await query.answer()
        await query.message.edit_text(
            f"🛠 **Post:** `{post_id}` | 📺 **Season:** `{season}`\n\n"
            f"Add, update, or remove qualities for `{season}`:",
            reply_markup=get_edit_season_qualities_keyboard(post_id, season, q_map)
        )

    elif data.startswith("edit_comb_menu_"):
        payload = data.removeprefix("edit_comb_menu_")
        post_id, season = payload.split("_", 1)
        post = await posts_col.find_one({"_id": post_id})
        if not post:
            return await query.answer("❌ Post not found.", show_alert=True)
        q_map = post.get("seasons", {}).get(season, {})
        comb_map = get_combined_map(q_map.get(COMBINED_QUALITY))
        state["post_id"] = post_id
        state["current_season"] = season
        state["current_q"] = None
        state["is_combined"] = True
        state["step"] = "COMBINED_MENU"
        await query.answer()
        await query.message.edit_text(
            f"🛠 **Post:** `{post_id}` | 📺 **Season:** `{season}` | 📦 **{COMBINED_QUALITY}**\n\n"
            f"Add, update, or remove qualities for **{COMBINED_QUALITY}**:",
            reply_markup=get_edit_combined_qualities_keyboard(post_id, season, comb_map)
        )

    elif data.startswith("rem_s_"):
        payload = data.removeprefix("rem_s_")
        post_id, season = payload.split("_", 1)
        await posts_col.update_one({"_id": post_id}, {"$unset": {f"seasons.{season}": ""}})
        post = await posts_col.find_one({"_id": post_id})
        seasons_data = post.get("seasons", {})
        await query.answer(f"Removed {season}", show_alert=False)
        await query.message.edit_text(
            f"🛠 **Editing Post:** `{post_id}`\n"
            f"🎬 **Title:** `{post.get('title')}`\n"
            f"🔊 **Audio:** `{post.get('audio')}`\n\n"
            f"Choose another field or season to update:",
            reply_markup=get_edit_seasons_keyboard(post_id, seasons_data)
        )

    elif data.startswith("edit_csq_"):
        payload = data.removeprefix("edit_csq_")
        parts = payload.rsplit("_", 2)
        if len(parts) != 3:
            return await query.answer("⚠️ Invalid button data.", show_alert=True)
        post_id, season, q = parts
        state["post_id"] = post_id
        state["current_season"] = season
        state["current_q"] = q
        state["is_combined"] = True
        state["step"] = "EDIT_LINK"
        await query.answer()
        await query.message.edit_text(
            f"🔗 Send the **new short link** (e.g. `https://shrtslug.biz/99YtQ`) or **@{FILE_STORE_BOT} `genlink`** for **{season} • {COMBINED_QUALITY} ({q})**:"
        )

    elif data.startswith("rem_csq_"):
        payload = data.removeprefix("rem_csq_")
        parts = payload.rsplit("_", 2)
        if len(parts) != 3:
            return await query.answer("⚠️ Invalid button data.", show_alert=True)
        post_id, season, q = parts
        post = await posts_col.find_one({"_id": post_id})
        q_map = (post or {}).get("seasons", {}).get(season, {})
        comb_map = get_combined_map(q_map.get(COMBINED_QUALITY))
        comb_map.pop(q, None)
        if comb_map:
            await posts_col.update_one(
                {"_id": post_id},
                {"$set": {f"seasons.{season}.{COMBINED_QUALITY}": comb_map}}
            )
        else:
            await posts_col.update_one(
                {"_id": post_id},
                {"$unset": {f"seasons.{season}.{COMBINED_QUALITY}": ""}}
            )
        await query.answer(f"Removed {q}", show_alert=False)
        await query.message.edit_text(
            f"🛠 **Post:** `{post_id}` | 📺 **Season:** `{season}` | 📦 **{COMBINED_QUALITY}**\n\n"
            f"Choose another quality to update:",
            reply_markup=get_edit_combined_qualities_keyboard(post_id, season, comb_map)
        )

    elif data.startswith("edit_sq_"):
        payload = data.removeprefix("edit_sq_")
        parts = payload.rsplit("_", 2)
        if len(parts) != 3:
            return await query.answer("⚠️ Invalid button data.", show_alert=True)
        post_id, season, q = parts
        state["post_id"] = post_id
        state["current_season"] = season
        state["current_q"] = q
        state["is_combined"] = False
        state["step"] = "EDIT_LINK"
        await query.answer()
        await query.message.edit_text(
            f"🔗 Send the **new short link** (e.g. `https://shrtslug.biz/99YtQ`) or **@{FILE_STORE_BOT} `genlink`** for **{season} • {q}**:"
        )

    elif data.startswith("rem_sq_"):
        payload = data.removeprefix("rem_sq_")
        parts = payload.rsplit("_", 2)
        if len(parts) != 3:
            return await query.answer("⚠️ Invalid button data.", show_alert=True)
        post_id, season, q = parts
        await posts_col.update_one({"_id": post_id}, {"$unset": {f"seasons.{season}.{q}": ""}})
        post = await posts_col.find_one({"_id": post_id})
        q_map = post.get("seasons", {}).get(season, {})
        await query.answer(f"Removed {q}", show_alert=False)
        await query.message.edit_text(
            f"🛠 **Post:** `{post_id}` | 📺 **Season:** `{season}`\n\n"
            f"Choose another quality to update:",
            reply_markup=get_edit_season_qualities_keyboard(post_id, season, q_map)
        )

    elif data.startswith("edit_back_"):
        post_id = data.removeprefix("edit_back_")
        post = await posts_col.find_one({"_id": post_id})
        if not post:
            return await query.answer("❌ Post not found.", show_alert=True)
        seasons_data = post.get("seasons", {})
        state["current_season"] = None
        state["current_q"] = None
        state["is_combined"] = False
        state["step"] = "MENU"
        await query.answer()
        await query.message.edit_text(
            f"🛠 **Editing Post:** `{post_id}`\n"
            f"🎬 **Title:** `{post.get('title')}`\n"
            f"🔊 **Audio:** `{post.get('audio')}`\n\n"
            f"Choose what you want to update:",
            reply_markup=get_edit_seasons_keyboard(post_id, seasons_data)
        )


# ================= STARTUP =================
if __name__ == "__main__":
    Thread(target=run_flask, daemon=True).start()
    print("Starting Pyrogram Bot...")
    app.run()
