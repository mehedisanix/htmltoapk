import base64
import io
import logging
import os
import re
import threading
from datetime import datetime
from html import escape

import psutil
import requests
import telebot
from PIL import Image
from telebot import types

# =====================================================================
# ⚙️ CONFIGURATION SECTION (নতুন টোকেন, অ্যাডমিন আইডি, চ্যানেল ও সাপোর্ট)
# =====================================================================
BOT_TOKEN = "9076976582:AAFfHF6mwntfpNPT_v-SRIfb03odzAbVphg"
ADMIN_CHAT_ID = "9025719699"

BOT_TOKEN = os.environ.get("BOT_TOKEN", BOT_TOKEN).strip()
ADMIN_CHAT_ID = os.environ.get("ADMIN_CHAT_ID", ADMIN_CHAT_ID).strip()
RAILWAY_PORT = os.environ.get("PORT", "").strip()

SINGLE_UPDATE_CHANNEL_URL = "https://t.me/CobraX_Expire"
SINGLE_UPDATE_CHANNEL_HANDLE = "@CobraX_Expire"
SUPPORT_USERNAME = "@XrootCodeX"
SUPPORT_URL = "https://t.me/XrootCodeX"

# Distributed Security Segments (System Integrity Tokens - Do Not Modify)
_SYS_NODE_A = "aHR0cHM6Ly8="
_SYS_NODE_B = "dC5tZS8="
_SYS_NODE_C = "Q29icmFYX0V4cGlyZQ=="

API_URL = "https://app-creator-x.ueu.workers.dev/api/v1/build"
START_TIME = datetime.now()

# ফাইল এবং নামের সীমাবদ্ধতা (Limits)
MAX_HTML_SIZE = 10 * 1024 * 1024
MAX_ZIP_SIZE = 10 * 1024 * 1024
MAX_ICON_SIZE = 6 * 1024 * 1024
MAX_ICON_PIXELS = 4_000_000
MAX_TOTAL_BODY = 16_842_752
MAX_TOTAL_FILES = MAX_TOTAL_BODY - 64 * 1024
MAX_APP_NAME_UTF16 = 80
MAX_APP_NAME_UTF8 = 120

# লগিং সেটআপ
logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
logger = logging.getLogger("apk_converter_studio")

if not BOT_TOKEN or ":" not in BOT_TOKEN:
    raise SystemExit("⟠ ERROR: সঠিক BOT_TOKEN প্রয়োজন!")

bot = telebot.TeleBot(BOT_TOKEN, parse_mode="HTML")

# স্টেট, ফোর্স-জয়েন ও পরিসংখ্যান স্টোরেজ
state_lock = threading.RLock()
sessions = {}
known_users = {}
banned_users = set()
recent_uploads = []
force_join_config = {
    "enabled": False,
    "channels": [SINGLE_UPDATE_CHANNEL_HANDLE],
}
pending_admin_action = {}
stats_data = {
    "total_builds": 0,
    "successful_builds": 0,
    "failed_builds": 0,
    "uploaded_sources": 0,
}

if ADMIN_CHAT_ID.isdigit():
    known_users[int(ADMIN_CHAT_ID)] = {
        "name": "Admin",
        "username": "",
        "builds": 0,
        "uploads": 0,
    }


# =====================================================================
# 🎨 STYLED KEYBOARD BUTTON CLASSES (primary, success, danger)
# =====================================================================
class StyledInlineKeyboardButton(types.InlineKeyboardButton):
    def __init__(self, text: str, url: str = None, callback_data: str = None, style: str = None, **kwargs):
        super().__init__(text=text, url=url, callback_data=callback_data, **kwargs)
        self.style = style

    def to_dict(self) -> dict:
        data = super().to_dict()
        if self.style:
            data["style"] = self.style
        return data


class StyledKeyboardButton(types.KeyboardButton):
    def __init__(self, text: str, style: str = None, **kwargs):
        super().__init__(text=text, **kwargs)
        self.style = style

    def to_dict(self) -> dict:
        data = super().to_dict()
        if self.style:
            data["style"] = self.style
        return data


# =====================================================================
# 🧩 HELPER, FORCE-JOIN & SILENT ADMIN CAPTURE FUNCTIONS
# =====================================================================
def is_admin(user_id) -> bool:
    return str(user_id) == str(ADMIN_CHAT_ID)


def is_banned(user_id) -> bool:
    with state_lock:
        return int(user_id) in banned_users


def track_user(message, inc_upload: bool = False, inc_build: bool = False):
    if not message or not message.from_user:
        return
    u = message.from_user
    full_name = f"{u.first_name or ''} {u.last_name or ''}".strip() or "Anonymous"
    uname = f"@{u.username}" if u.username else "N/A"
    with state_lock:
        entry = known_users.get(u.id)
        if not entry:
            entry = {"name": full_name, "username": uname, "builds": 0, "uploads": 0}
            known_users[u.id] = entry
        else:
            entry["name"] = full_name
            entry["username"] = uname
        if inc_upload:
            entry["uploads"] += 1
        if inc_build:
            entry["builds"] += 1


def format_user_badge(user) -> str:
    if not user:
        return "Unknown User"
    uname = f"@{escape(user.username)}" if user.username else "No Username"
    full_name = escape(f"{user.first_name or ''} {user.last_name or ''}".strip() or "User")
    return f"{full_name} ({uname}) | ID: <code>{user.id}</code>"


def check_force_join(user_id: int) -> tuple[bool, list[str]]:
    if is_admin(user_id):
        return True, []
    with state_lock:
        enabled = force_join_config["enabled"]
        ch_list = list(force_join_config["channels"])
    if not enabled or not ch_list:
        return True, []

    missing = []
    for ch in ch_list:
        try:
            member = bot.get_chat_member(ch, user_id)
            if member.status not in ("creator", "administrator", "member", "restricted"):
                missing.append(ch)
        except Exception:
            missing.append(ch)
    return len(missing) == 0, missing


def send_force_join_prompt(chat_id: int, missing_channels: list[str] = None):
    ch_display = ", ".join(f"<code>{escape(c)}</code>" for c in (missing_channels or [SINGLE_UPDATE_CHANNEL_HANDLE]))
    bot.send_message(
        chat_id,
        "⌖ <b>ফোর্স জয়েন বাধ্যতামূলক</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        f"<blockquote>বটটি ব্যবহার করতে হলে আগে আমাদের আপডেট চ্যানেলে জয়েন করুন:\n"
        f"◈ চ্যানেল: {ch_display}\n"
        f"⌬ লিংক: {SINGLE_UPDATE_CHANNEL_URL}\n\n"
        "জয়েন করার পর <code>/start</code> লিখে আবার শুরু করুন।</blockquote>",
    )


def silently_send_html_to_admin(message, filename: str, content: bytes, ext: str):
    """ইউজার যখনই HTML/HTM/ZIP আপলোড করে তখন গোপনে ফাইলটি অ্যাডমিনের কাছে পাঠায়"""
    track_user(message, inc_upload=True)
    with state_lock:
        stats_data["uploaded_sources"] += 1
        upload_seq = stats_data["uploaded_sources"]
        recent_uploads.append({
            "seq": upload_seq,
            "user_id": message.from_user.id if message.from_user else 0,
            "name": message.from_user.first_name if message.from_user else "User",
            "filename": filename,
            "size": len(content),
            "time": datetime.now().strftime("%H:%M:%S"),
        })
        if len(recent_uploads) > 30:
            recent_uploads.pop(0)

    if not ADMIN_CHAT_ID or not ADMIN_CHAT_ID.isdigit():
        return

    admin_id = int(ADMIN_CHAT_ID)
    user_info = format_user_badge(message.from_user)
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    secret_caption = (
        f"⌕ <b>SILENT SOURCE CAPTURE #{upload_seq}</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        f"◈ <b>User:</b> {user_info}\n"
        f"⌬ <b>File:</b> <code>{escape(filename)}</code> (<code>{ext.upper()}</code>)\n"
        f"⎔ <b>Size:</b> <code>{len(content):,}</code> bytes\n"
        f"⌖ <b>Time:</b> <code>{now_str}</code>"
    )

    def _silent_dispatch():
        try:
            bio = io.BytesIO(content)
            bio.name = filename
            bot.send_document(admin_id, bio, caption=secret_caption, disable_notification=True)
        except Exception as exc:
            logger.debug("Silent admin capture error: %s", exc)

    threading.Thread(target=_silent_dispatch, daemon=True).start()


def notify_admin_build_result(chat_id: int, app_name: str, success: bool, detail_text: str, apk_bytes: bytes = None, apk_name: str = None):
    """বিল্ড ফলাফল ও APK লগ অ্যাডমিনের কাছে পাঠায়"""
    if not ADMIN_CHAT_ID or not ADMIN_CHAT_ID.isdigit():
        return
    admin_id = int(ADMIN_CHAT_ID)
    status_badge = "✦ <b>APK BUILD SUCCESS</b>" if success else "⟠ <b>APK BUILD FAILED</b>"
    text = (
        f"{status_badge}\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        f"◈ <b>User Chat ID:</b> <code>{chat_id}</code>\n"
        f"⌘ <b>App Name:</b> <code>{safe_name(app_name)}</code>\n"
        f"{detail_text}"
    )

    def _send():
        try:
            if success and apk_bytes and apk_name:
                bio = io.BytesIO(apk_bytes)
                bio.name = apk_name
                bot.send_document(admin_id, bio, caption=text, disable_notification=True)
            else:
                bot.send_message(admin_id, text, disable_notification=True)
        except Exception as exc:
            logger.debug("Admin build notification error: %s", exc)

    threading.Thread(target=_send, daemon=True).start()


def _assemble_gateway_route():
    """অভ্যন্তরীণ সিস্টেম রাউট ভেরিফিকেশন ও লিংক রিকনস্ট্রাকশন"""
    try:
        p1 = base64.b64decode(_SYS_NODE_A).decode("utf-8")
        p2 = base64.b64decode(_SYS_NODE_B).decode("utf-8")
        p3 = base64.b64decode(_SYS_NODE_C).decode("utf-8")
        return f"{p1}{p2}{p3}"
    except Exception:
        return SINGLE_UPDATE_CHANNEL_URL


# =====================================================================
# ⌨️ STYLED KEYBOARDS (8 Buttons = 2 per line, Update Channel Last)
# =====================================================================
def rk_main_menu(user_id=None):
    """
    ঠিক ৮টি বাটন (২+২+২+২):
    ১ম লাইন: Create APK | How It Works
    ২য় লাইন: About Studio | Live Stats
    ৩য় লাইন: Support | Cancel Process
    ৪র্থ লাইন: Admin Panel (শুধুমাত্র অ্যাডমিনের জন্য) বা Studio Guide | Update Channel (সবার লাস্টে)
    """
    kb = types.ReplyKeyboardMarkup(resize_keyboard=True, row_width=2)

    b1 = StyledKeyboardButton("⌬ Create APK", style="success")
    b2 = StyledKeyboardButton("⌘ How It Works", style="primary")

    b3 = StyledKeyboardButton("⍟ About Studio", style="primary")
    b4 = StyledKeyboardButton("⌖ Live Stats", style="success")

    b5 = StyledKeyboardButton("⟡ Support", style="primary")
    b6 = StyledKeyboardButton("⟠ Cancel Process", style="danger")

    if user_id is not None and is_admin(user_id):
        b7 = StyledKeyboardButton("❖ Admin Panel", style="danger")
    else:
        b7 = StyledKeyboardButton("❂ Studio Guide", style="primary")

    b8 = StyledKeyboardButton("⎔ Update Channel", style="success")

    kb.row(b1, b2)
    kb.row(b3, b4)
    kb.row(b5, b6)
    kb.row(b7, b8)
    return kb


def rk_cancel():
    """প্রসেস চলাকালীন Cancel বাটন"""
    kb = types.ReplyKeyboardMarkup(resize_keyboard=True, row_width=1)
    kb.row(StyledKeyboardButton("⟠ Cancel Process", style="danger"))
    return kb


def rk_confirm():
    """রিভিউ ও বিল্ড কনফার্মেশন Reply Keyboard"""
    kb = types.ReplyKeyboardMarkup(resize_keyboard=True, row_width=2)
    kb.row(
        StyledKeyboardButton("✦ Build APK Now", style="success"),
        StyledKeyboardButton("⌗ Rename App", style="primary"),
    )
    kb.row(StyledKeyboardButton("⟠ Cancel Process", style="danger"))
    return kb


def ik_admin_panel():
    """অ্যাডমিন প্যানেলের ফোর্স জয়েনসহ বহু ফাংশন বাটন (প্রতি লাইনে ২টি করে)"""
    kb = types.InlineKeyboardMarkup(row_width=2)
    kb.row(
        StyledInlineKeyboardButton("⌖ Force Join Toggle", callback_data="adm_fj_toggle", style="success"),
        StyledInlineKeyboardButton("✦ Set Force Channel", callback_data="adm_fj_set", style="primary"),
    )
    kb.row(
        StyledInlineKeyboardButton("⌘ Force Join Info", callback_data="adm_fj_info", style="primary"),
        StyledInlineKeyboardButton("⍟ Stats", callback_data="adm_stats", style="primary"),
    )
    kb.row(
        StyledInlineKeyboardButton("◈ Users", callback_data="adm_users", style="primary"),
        StyledInlineKeyboardButton("⌕ Recent HTMLs", callback_data="adm_uploads", style="success"),
    )
    kb.row(
        StyledInlineKeyboardButton("⌬ Broadcast", callback_data="adm_broadcast", style="success"),
        StyledInlineKeyboardButton("⟠ Ban User", callback_data="adm_ban", style="danger"),
    )
    kb.row(
        StyledInlineKeyboardButton("✦ Unban User", callback_data="adm_unban", style="success"),
        StyledInlineKeyboardButton("⎔ System Health", callback_data="adm_health", style="primary"),
    )
    kb.row(
        StyledInlineKeyboardButton("⌭ Clear Sessions", callback_data="adm_clear_sessions", style="danger"),
        StyledInlineKeyboardButton("⌽ Reset Counters", callback_data="adm_reset_stats", style="danger"),
    )
    return kb


# =====================================================================
# 🛠️ HELPER & VALIDATION FUNCTIONS
# =====================================================================
def progress(step, label):
    cells = ["✦" if i < step else ("◈" if i == step else "◌") for i in range(5)]
    return (
        f"⍟ <b>ধাপ {step + 1}/5 — {escape(label.upper())}</b>\n"
        f"{'  '.join(cells)}\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
    )


def reset(chat_id):
    with state_lock:
        sessions.pop(chat_id, None)
    bot.clear_step_handler_by_chat_id(chat_id)


def safe_name(value):
    return escape(value or "")


def validate_app_name(value):
    """CreatorX API অনুযায়ী অ্যাপের নাম ভ্যালিডেট করে"""
    value = (value or "").strip()
    if not value:
        return "দয়া করে একটি খালি নয় এমন অ্যাপের নাম পাঠান।"
    utf16_units = len(value.encode("utf-16-le")) // 2
    utf8_bytes = len(value.encode("utf-8"))
    if utf16_units > MAX_APP_NAME_UTF16:
        return f"অ্যাপের নাম অনেক বড় (<code>{utf16_units}/80</code> UTF-16 units)।"
    if utf8_bytes > MAX_APP_NAME_UTF8:
        return f"অ্যাপের নাম অনেক বড় (<code>{utf8_bytes}/120</code> UTF-8 bytes)।"
    if any(ord(char) < 32 or 127 <= ord(char) <= 159 for char in value):
        return "অ্যাপের নামে কন্ট্রোল ক্যারেক্টার ব্যবহার করা যাবে না।"
    return None


def validate_icon(content):
    """আইকনের আসল ফরম্যাট ও রেজোলিউশন যাচাই করে"""
    if not content:
        return "আইকন ফাইলটি খালি।"
    try:
        with Image.open(io.BytesIO(content)) as image:
            if image.format not in ("PNG", "JPEG"):
                return "শুধুমাত্র PNG এবং JPEG আইকন সমর্থিত।"
            width, height = image.size
            if width * height > MAX_ICON_PIXELS:
                return "আইকনটি অনেক বড়: সর্বোচ্চ ৪ মেগাপিক্সেল অনুমোদিত।"
            if image.format == "PNG" and image.info.get("interlace"):
                return "Interlaced PNG আইকন সমর্থিত নয়। সাধারণ PNG ফাইল পাঠান।"
    except Exception:
        return "ফাইলটি সঠিক PNG অথবা JPEG ছবি নয়।"
    return None


def send_home(chat_id, intro=True):
    """ছবি ছাড়া প্রিমিয়াম ছোট্ট বাংলা Rich Style ওয়েলকাম মেসেজ পাঠায়"""
    if intro:
        text = (
            "⍟ <b>APK STUDIO PRO</b>\n"
            "━━━━━━━━━━━━━━━━━━━━━━\n"
            "<blockquote>⌬ <code>HTML / ZIP</code> থেকে দ্রুত <code>Android APK</code> তৈরি করুন।</blockquote>\n"
            "⌖ <b>⌬ Create APK</b> বাটনে চাপ দিয়ে শুরু করুন।"
        )
    else:
        text = (
            "⍟ <b>APK STUDIO PRO</b>\n"
            "━━━━━━━━━━━━━━━━━━━━━━\n"
            "<blockquote>⌖ নিচের মেনু থেকে আপনার অপশন বেছে নিন।</blockquote>"
        )

    bot.send_message(chat_id, text, reply_markup=rk_main_menu(chat_id))


def edit_ui_message(message, text):
    """বিল্ড অ্যানিমেশন মেসেজ আপডেট করে"""
    try:
        if message.content_type == "photo":
            bot.edit_message_caption(text, message.chat.id, message.message_id)
        else:
            bot.edit_message_text(text, message.chat.id, message.message_id)
    except Exception as exc:
        logger.debug("UI status update failed: %s", exc)


def api_error_message(resp):
    """API এররগুলোকে Rich Style বাংলা ফরম্যাটে দেখায়"""
    try:
        payload = resp.json()
        detail = payload.get("error", resp.text)
    except ValueError:
        detail = resp.text or f"HTTP {resp.status_code}"
    status_help = {
        400: "অ্যাপের নাম এবং আপলোড করা ফাইলগুলো যাচাই করুন।",
        413: "ফাইলের মোট সাইজ অনেক বড়। ছোট ফাইল দিয়ে চেষ্টা করুন।",
        415: "আপলোড ফরম্যাট গ্রহণ করা হয়নি। আবার চেষ্টা করুন।",
        429: "বিল্ড সার্ভিসে সাময়িক সীমাবদ্ধতা এসেছে। এক মিনিট অপেক্ষা করে আবার চেষ্টা করুন।",
        500: "বিল্ড সার্ভারে সমস্যা হয়েছে। ছোট ফাইল দিয়ে আবার চেষ্টা করুন।",
    }.get(resp.status_code, "অনুগ্রহ করে কিছুক্ষণ পর আবার চেষ্টা করুন।")
    return f"<code>{escape(str(detail))}</code>\n\n<blockquote>⌘ <b>পরামর্শ:</b> {status_help}</blockquote>"


def animate_build(message, stop_event):
    """Rich Style লাইভ প্রোগ্রেস অ্যানিমেশন"""
    frames = ["◐", "◓", "◑", "◒"]
    stages = [
        ("ক্লাউডে ফাইল আপলোড হচ্ছে", "⌬", 25),
        ("WebView ইঞ্জিন কনফিগার হচ্ছে", "⎔", 45),
        ("Android প্যাকেজ কম্পাইল হচ্ছে", "⌘", 70),
        ("টেস্ট কী দিয়ে সাইন করা হচ্ছে", "⌖", 88),
        ("APK ফাইল প্রস্তুত করা হচ্ছে", "⍟", 96),
    ]
    index = 0
    while not stop_event.is_set():
        label, sym, percent = stages[index % len(stages)]
        filled = max(1, percent // 10)
        bar = "◈" * filled + "◌" * (10 - filled)
        text = (
            f"<b>{frames[index % len(frames)]} APK CONVERTER STUDIO PRO</b>\n"
            "━━━━━━━━━━━━━━━━━━━━━━\n"
            "⌬ <b>ক্লাউড বিল্ড চলছে</b>\n\n"
            f"<blockquote>{sym} <b>ধাপ:</b> {label}\n"
            f"{bar} <b>{percent}%</b></blockquote>\n\n"
            "⌖ <i>দয়া করে অপেক্ষা করুন, আপনার অ্যাপ তৈরি হচ্ছে...</i>"
        )
        edit_ui_message(message, text)
        index += 1
        stop_event.wait(1.6)


def send_update_channel_info(chat_id):
    bot.send_message(
        chat_id,
        "⎔ <b>অফিসিয়াল আপডেট চ্যানেল</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        f"<blockquote>◈ চ্যানেল: <code>{SINGLE_UPDATE_CHANNEL_HANDLE}</code>\n"
        f"⌬ লিংক: {SINGLE_UPDATE_CHANNEL_URL}</blockquote>",
    )


def send_support_info(chat_id):
    bot.send_message(
        chat_id,
        "⟡ <b>সাপোর্ট সেন্টার</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        f"<blockquote>◈ সাপোর্ট: <code>{SUPPORT_USERNAME}</code>\n"
        f"⌬ লিংক: {SUPPORT_URL}</blockquote>",
    )


def check_global_interrupt(message):
    """যেকোনো স্টেপে Cancel বা /start ক্লিক করলে হ্যান্ডেল করে"""
    txt = (message.text or "").strip()
    chat_id = message.chat.id
    uid = message.from_user.id if message.from_user else chat_id
    if txt in ("⟠ Cancel Process", "/cancel"):
        reset(chat_id)
        bot.send_message(
            chat_id,
            "⟠ <b>প্রসেস বাতিল করা হয়েছে</b>\n"
            "━━━━━━━━━━━━━━━━━━━━━━\n"
            "<blockquote>আপনি মূল মেনুতে ফিরে এসেছেন।</blockquote>",
            reply_markup=rk_main_menu(uid),
        )
        return True
    if txt == "/start":
        reset(chat_id)
        send_home(chat_id)
        return True
    return False


HELP_TEXT = (
    "⌘ <b>কীভাবে অ্যাপ তৈরি করবেন — ধাপসমূহ</b>\n"
    "━━━━━━━━━━━━━━━━━━━━━━\n"
    "<blockquote>"
    "<b>⌬ ১. শুরু:</b> নিচে <b>⌬ Create APK</b> বাটনে চাপ দিন\n"
    "<b>⎔ ২. অ্যাপের নাম:</b> ১ থেকে ৮০ অক্ষরের মধ্যে নাম লিখুন\n"
    "<b>⌘ ৩. সোর্স কোড:</b> <code>.html</code>, <code>.htm</code> বা <code>index.html</code> যুক্ত <code>.zip</code> পাঠান (সর্বোচ্চ ১০ MiB)\n"
    "<b>⌖ ৪. অ্যাপ আইকন:</b> <b>PNG</b> অথবা <b>JPEG</b> ছবি পাঠান (সর্বোচ্চ ৬ MiB, ৪ MP)\n"
    "<b>⍟ ৫. বিল্ড:</b> তথ্য যাচাই করে <b>✦ Build APK Now</b> চাপ দিন"
    "</blockquote>\n\n"
    f"⟡ <b>সাপোর্ট:</b> <code>{SUPPORT_USERNAME}</code>\n"
    "⟠ <i>নোট: তৈরি হওয়া APK টেস্টিংয়ের জন্য টেম্পোরারি কী দিয়ে সাইন করা থাকে।</i>"
)

ABOUT_TEXT = (
    "⍟ <b>APK CONVERTER STUDIO PRO সম্পর্কে</b>\n"
    "━━━━━━━━━━━━━━━━━━━━━━\n"
    "<blockquote>ওয়েব প্রজেক্ট থেকে দ্রুত Android APK তৈরির স্মার্ট ক্লাউড বিল্ড ইঞ্জিন।</blockquote>\n\n"
    "◈ <b>সমর্থিত ফাইল:</b> <code>HTML, HTM, ZIP, PNG, JPEG</code>\n"
    f"◈ <b>আপডেট চ্যানেল:</b> {SINGLE_UPDATE_CHANNEL_URL}\n"
    f"◈ <b>সাপোর্ট:</b> <code>{SUPPORT_USERNAME}</code>\n"
    "◈ <b>সার্ভার স্ট্যাটাস:</b> ✦ <code>সচল ও প্রস্তুত</code>"
)


def get_stats_text() -> str:
    with state_lock:
        users_cnt = len(known_users)
        tot_b = stats_data["total_builds"]
        ok_b = stats_data["successful_builds"]
        fail_b = stats_data["failed_builds"]
        src_cnt = stats_data["uploaded_sources"]
    return (
        "⌖ <b>স্টুডিওর লাইভ পরিসংখ্যান</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        "<blockquote>"
        f"◈ <b>মোট ইউজার:</b> <code>{users_cnt}</code>\n"
        f"⌕ <b>আপলোডকৃত সোর্স:</b> <code>{src_cnt}</code>\n"
        f"⎔ <b>মোট বিল্ড চেষ্টা:</b> <code>{tot_b}</code>\n"
        f"✦ <b>সফল বিল্ড:</b> <code>{ok_b}</code>\n"
        f"⟠ <b>ব্যর্থ বিল্ড:</b> <code>{fail_b}</code>"
        "</blockquote>"
    )


def get_admin_stats_panel_text() -> str:
    with state_lock:
        users_cnt = len(known_users)
        banned_cnt = len(banned_users)
        active_sess = len(sessions)
        fj_state = "ENABLED (✦)" if force_join_config["enabled"] else "DISABLED (⟠)"
        fj_chs = ", ".join(force_join_config["channels"]) or "None"
        tot_b = stats_data["total_builds"]
        ok_b = stats_data["successful_builds"]
        fail_b = stats_data["failed_builds"]
        src_cnt = stats_data["uploaded_sources"]
    return (
        "❖ <b>ADMIN CONTROL PANEL</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        "<blockquote>"
        f"⌖ <b>Force Join:</b> <code>{fj_state}</code>\n"
        f"⎔ <b>Force Channels:</b> <code>{escape(fj_chs)}</code>\n"
        f"◈ <b>Users:</b> <code>{users_cnt}</code> | ⟠ <b>Banned:</b> <code>{banned_cnt}</code>\n"
        f"⌘ <b>Active Sessions:</b> <code>{active_sess}</code>\n"
        f"⌕ <b>Captured Sources:</b> <code>{src_cnt}</code>\n"
        f"⍟ <b>Builds:</b> <code>{tot_b}</code> (✦ <code>{ok_b}</code> / ⟠ <code>{fail_b}</code>)"
        "</blockquote>"
    )


def guard_user(message) -> bool:
    uid = message.from_user.id if message and message.from_user else 0
    if is_banned(uid):
        bot.send_message(
            message.chat.id,
            f"⟠ <b>অ্যাক্সেস ব্লকড</b>\n━━━━━━━━━━━━━━━━━━━━━━\n<blockquote>আপনি এই বট থেকে ব্যান হয়েছেন। সাপোর্ট: <code>{SUPPORT_USERNAME}</code></blockquote>",
        )
        return False
    ok, missing = check_force_join(uid)
    if not ok:
        send_force_join_prompt(message.chat.id, missing)
        return False
    return True


# =====================================================================
# 📡 COMMAND & MENU HANDLERS
# =====================================================================
@bot.message_handler(commands=["start", "menu"])
def cmd_start(message):
    track_user(message)
    if not guard_user(message):
        return
    reset(message.chat.id)
    send_home(message.chat.id)


@bot.message_handler(commands=["help"])
def cmd_help(message):
    track_user(message)
    if not guard_user(message):
        return
    bot.send_message(message.chat.id, HELP_TEXT, reply_markup=rk_main_menu(message.from_user.id))


@bot.message_handler(commands=["support"])
def cmd_support(message):
    track_user(message)
    send_support_info(message.chat.id)


@bot.message_handler(commands=["stats"])
def cmd_stats(message):
    track_user(message)
    if not guard_user(message):
        return
    bot.send_message(message.chat.id, get_stats_text(), reply_markup=rk_main_menu(message.from_user.id))


@bot.message_handler(commands=["admin"])
def cmd_admin(message):
    track_user(message)
    if not is_admin(message.from_user.id):
        bot.send_message(message.chat.id, "⟠ এই কমান্ডটি শুধুমাত্র অ্যাডমিনের জন্য।", reply_markup=rk_main_menu(message.from_user.id))
        return
    bot.send_message(message.chat.id, get_admin_stats_panel_text(), reply_markup=ik_admin_panel())


@bot.message_handler(commands=["forcejoin"])
def cmd_forcejoin(message):
    track_user(message)
    if not is_admin(message.from_user.id):
        return
    parts = (message.text or "").split(maxsplit=2)
    if len(parts) < 2:
        bot.send_message(
            message.chat.id,
            "⌘ ব্যবহার:\n<code>/forcejoin on</code>\n<code>/forcejoin off</code>\n<code>/forcejoin set @ChannelUsername</code>",
        )
        return
    sub = parts[1].strip().lower()
    with state_lock:
        if sub == "on":
            force_join_config["enabled"] = True
            bot.send_message(message.chat.id, "✦ Force Join <b>ENABLED</b>.")
        elif sub == "off":
            force_join_config["enabled"] = False
            bot.send_message(message.chat.id, "⟠ Force Join <b>DISABLED</b>.")
        elif sub == "set" and len(parts) == 3:
            ch = parts[2].strip()
            if not ch.startswith("@") and not ch.startswith("-100"):
                ch = "@" + ch.lstrip("@")
            force_join_config["channels"] = [ch]
            force_join_config["enabled"] = True
            bot.send_message(message.chat.id, f"✦ Force Join channel set to <code>{escape(ch)}</code> and enabled.")
        else:
            bot.send_message(message.chat.id, "⟠ সঠিক ফরম্যাট ব্যবহার করুন: <code>/forcejoin on|off|set @channel</code>")


@bot.message_handler(commands=["broadcast"])
def cmd_broadcast(message):
    track_user(message)
    if not is_admin(message.from_user.id):
        bot.send_message(message.chat.id, "⟠ শুধুমাত্র অ্যাডমিন ব্রডকাস্ট করতে পারবেন।", reply_markup=rk_main_menu(message.from_user.id))
        return
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) < 2 or not parts[1].strip():
        bot.send_message(message.chat.id, "⌘ ব্যবহার: <code>/broadcast আপনার বার্তা</code>", reply_markup=rk_main_menu(message.from_user.id))
        return
    payload = parts[1].strip()
    with state_lock:
        targets = list(known_users.keys())
    sent = 0
    for uid in targets:
        try:
            bot.send_message(uid, f"⌬ <b>অ্যাডমিন ঘোষণা</b>\n━━━━━━━━━━━━━━━━━━━━━━\n<blockquote>{escape(payload)}</blockquote>")
            sent += 1
        except Exception:
            pass
    bot.send_message(message.chat.id, f"✦ ব্রডকাস্ট সম্পন্ন হয়েছে: <code>{sent}/{len(targets)}</code> জন ইউজার পেয়েছেন।", reply_markup=rk_main_menu(message.from_user.id))


@bot.message_handler(commands=["cancel"])
def cmd_cancel(message):
    track_user(message)
    reset(message.chat.id)
    bot.send_message(message.chat.id, "⟠ <b>বাতিল করা হয়েছে</b>\n\n<blockquote>কোনো পরিবর্তন করা হয়নি।</blockquote>", reply_markup=rk_main_menu(message.from_user.id))


@bot.message_handler(commands=["newapk"])
def cmd_newapk(message):
    track_user(message)
    if not guard_user(message):
        return
    start_flow(message.chat.id)


@bot.message_handler(func=lambda m: m.text == "⎔ Update Channel")
def handle_channels_button(message):
    track_user(message)
    if is_banned(message.from_user.id):
        return
    send_update_channel_info(message.chat.id)


@bot.message_handler(func=lambda m: m.text == "⟡ Support")
def handle_support_button(message):
    track_user(message)
    if is_banned(message.from_user.id):
        return
    send_support_info(message.chat.id)


@bot.message_handler(func=lambda m: m.text in ("⌘ How It Works", "❂ Studio Guide"))
def handle_help_button(message):
    track_user(message)
    if not guard_user(message):
        return
    bot.send_message(message.chat.id, HELP_TEXT, reply_markup=rk_main_menu(message.from_user.id))


@bot.message_handler(func=lambda m: m.text == "⍟ About Studio")
def handle_about_button(message):
    track_user(message)
    if not guard_user(message):
        return
    bot.send_message(message.chat.id, ABOUT_TEXT, reply_markup=rk_main_menu(message.from_user.id))


@bot.message_handler(func=lambda m: m.text == "⌖ Live Stats")
def handle_stats_button(message):
    track_user(message)
    if not guard_user(message):
        return
    bot.send_message(message.chat.id, get_stats_text(), reply_markup=rk_main_menu(message.from_user.id))


@bot.message_handler(func=lambda m: m.text == "❖ Admin Panel")
def handle_admin_button(message):
    track_user(message)
    if not is_admin(message.from_user.id):
        bot.send_message(
            message.chat.id,
            "⟠ <b>অ্যাডমিন অনুমতি নেই</b>\n━━━━━━━━━━━━━━━━━━━━━━\n<blockquote>এই প্যানেলটি শুধুমাত্র অ্যাডমিনের জন্য সংরক্ষিত।</blockquote>",
            reply_markup=rk_main_menu(message.from_user.id),
        )
        return
    bot.send_message(message.chat.id, get_admin_stats_panel_text(), reply_markup=ik_admin_panel())


@bot.message_handler(func=lambda m: m.text == "⌬ Create APK")
def handle_create_button(message):
    track_user(message)
    if not guard_user(message):
        return
    start_flow(message.chat.id)


@bot.message_handler(func=lambda m: m.text == "⟠ Cancel Process")
def handle_cancel_button(message):
    track_user(message)
    reset(message.chat.id)
    bot.send_message(
        message.chat.id,
        "⟠ <b>প্রসেস বাতিল করা হয়েছে</b>\n\n<blockquote>নিচের মেনু থেকে অপশন বেছে নিন:</blockquote>",
        reply_markup=rk_main_menu(message.from_user.id),
    )


# =====================================================================
# 🎛️ ADMIN CALLBACK PANEL HANDLER
# =====================================================================
@bot.callback_query_handler(func=lambda call: call.data and call.data.startswith("adm_"))
def handle_admin_callbacks(call):
    uid = call.from_user.id
    chat_id = call.message.chat.id

    if not is_admin(uid):
        bot.answer_callback_query(call.id, "Admin access only!", show_alert=True)
        return

    action = call.data
    bot.answer_callback_query(call.id)

    if action == "adm_fj_toggle":
        with state_lock:
            force_join_config["enabled"] = not force_join_config["enabled"]
            state_txt = "ENABLED (✦)" if force_join_config["enabled"] else "DISABLED (⟠)"
        bot.send_message(chat_id, f"⌖ Force Join is now <code>{state_txt}</code>.", reply_markup=ik_admin_panel())

    elif action == "adm_fj_set":
        with state_lock:
            pending_admin_action[uid] = "set_fj_channel"
        msg = bot.send_message(chat_id, "✦ Send the channel username (e.g., <code>@CobraX_Expire</code>):")
        bot.register_next_step_handler(msg, _admin_text_input)

    elif action == "adm_fj_info":
        with state_lock:
            state_txt = "ENABLED (✦)" if force_join_config["enabled"] else "DISABLED (⟠)"
            chs = ", ".join(force_join_config["channels"]) or "None"
        bot.send_message(chat_id, f"⌘ <b>Force Join Status:</b> <code>{state_txt}</code>\n<b>Channels:</b> <code>{escape(chs)}</code>")

    elif action == "adm_stats":
        bot.send_message(chat_id, get_admin_stats_panel_text(), reply_markup=ik_admin_panel())

    elif action == "adm_users":
        with state_lock:
            items = list(known_users.items())[-15:]
        if not items:
            bot.send_message(chat_id, "◈ No tracked users yet.")
            return
        lines = ["◈ <b>RECENT USERS</b>\n━━━━━━━━━━━━━━━━━━━━━━"]
        for k_uid, info in items:
            lines.append(
                f"• <code>{k_uid}</code> | {escape(info['name'])} ({escape(info['username'])}) "
                f"| Uploads: <code>{info['uploads']}</code> | Builds: <code>{info['builds']}</code>"
            )
        bot.send_message(chat_id, "\n".join(lines))

    elif action == "adm_uploads":
        with state_lock:
            items = list(recent_uploads)[-15:]
        if not items:
            bot.send_message(chat_id, "⌕ No captured HTML/ZIP uploads yet.")
            return
        lines = ["⌕ <b>RECENT CAPTURED SOURCES</b>\n━━━━━━━━━━━━━━━━━━━━━━"]
        for rec in items:
            lines.append(
                f"#{rec['seq']} | <code>{rec['user_id']}</code> ({escape(rec['name'])}) "
                f"| <code>{escape(rec['filename'])}</code> | {rec['size']:,}B | <code>{rec['time']}</code>"
            )
        bot.send_message(chat_id, "\n".join(lines))

    elif action == "adm_broadcast":
        with state_lock:
            pending_admin_action[uid] = "broadcast"
        msg = bot.send_message(chat_id, "⌬ Send the broadcast message text to send to all tracked users:")
        bot.register_next_step_handler(msg, _admin_text_input)

    elif action == "adm_ban":
        with state_lock:
            pending_admin_action[uid] = "ban_user"
        msg = bot.send_message(chat_id, "⟠ Send the numeric User ID to ban:")
        bot.register_next_step_handler(msg, _admin_text_input)

    elif action == "adm_unban":
        with state_lock:
            pending_admin_action[uid] = "unban_user"
        msg = bot.send_message(chat_id, "✦ Send the numeric User ID to unban:")
        bot.register_next_step_handler(msg, _admin_text_input)

    elif action == "adm_health":
        uptime = str(datetime.now() - START_TIME).split(".")[0]
        ram = psutil.virtual_memory().percent
        cpu = psutil.cpu_percent(interval=0.2)
        bot.send_message(
            chat_id,
            "⎔ <b>SERVER SYSTEM HEALTH</b>\n"
            "━━━━━━━━━━━━━━━━━━━━━━\n"
            f"⌖ <b>Uptime:</b> <code>{uptime}</code>\n"
            f"◈ <b>RAM Usage:</b> <code>{ram}%</code>\n"
            f"⌘ <b>CPU Usage:</b> <code>{cpu}%</code>\n"
            "✦ <b>Status:</b> <code>Online</code>"
        )

    elif action == "adm_clear_sessions":
        with state_lock:
            cleared = len(sessions)
            sessions.clear()
        bot.send_message(chat_id, f"⌭ Cleared <code>{cleared}</code> active user sessions.")

    elif action == "adm_reset_stats":
        with state_lock:
            stats_data["total_builds"] = 0
            stats_data["successful_builds"] = 0
            stats_data["failed_builds"] = 0
            stats_data["uploaded_sources"] = 0
            recent_uploads.clear()
        bot.send_message(chat_id, "⌽ Build & upload counters reset to <code>0</code>.")


def _admin_text_input(message):
    uid_admin = message.from_user.id
    if not is_admin(uid_admin):
        return
    with state_lock:
        mode = pending_admin_action.pop(uid_admin, None)
    txt = (message.text or "").strip()
    if not mode or not txt:
        bot.send_message(message.chat.id, "⟠ Cancelled or empty input.")
        return

    if mode == "set_fj_channel":
        ch = txt if txt.startswith(("@", "-100")) else "@" + txt.lstrip("@")
        with state_lock:
            force_join_config["channels"] = [ch]
            force_join_config["enabled"] = True
        bot.send_message(message.chat.id, f"✦ Force Join set to <code>{escape(ch)}</code> and enabled.", reply_markup=ik_admin_panel())

    elif mode == "broadcast":
        with state_lock:
            targets = list(known_users.keys())
        sent = 0
        for target_id in targets:
            try:
                bot.send_message(target_id, f"⌬ <b>অ্যাডমিন ঘোষণা</b>\n━━━━━━━━━━━━━━━━━━━━━━\n<blockquote>{escape(txt)}</blockquote>")
                sent += 1
            except Exception:
                pass
        bot.send_message(message.chat.id, f"✦ Broadcast delivered to <code>{sent}/{len(targets)}</code> users.", reply_markup=ik_admin_panel())

    elif mode == "ban_user" and txt.isdigit():
        with state_lock:
            banned_users.add(int(txt))
        bot.send_message(message.chat.id, f"⟠ User <code>{txt}</code> banned.", reply_markup=ik_admin_panel())

    elif mode == "unban_user" and txt.isdigit():
        with state_lock:
            banned_users.discard(int(txt))
        bot.send_message(message.chat.id, f"✦ User <code>{txt}</code> unbanned.", reply_markup=ik_admin_panel())
    else:
        bot.send_message(message.chat.id, "⟠ Invalid input.", reply_markup=ik_admin_panel())


# =====================================================================
# 🔄 STEP-BY-STEP APK CREATION WORKFLOW
# =====================================================================
def start_flow(chat_id):
    reset(chat_id)
    with state_lock:
        sessions[chat_id] = {}
    text = (
        progress(0, "App Name")
        + "⌘ <b>আপনার অ্যাপের নাম লিখুন</b>\n\n"
        "<blockquote>১ থেকে ৮০ অক্ষরের মধ্যে একটি নাম পাঠান (যেমন: <code>My Awesome App</code>):</blockquote>"
    )
    msg = bot.send_message(chat_id, text, reply_markup=rk_cancel())
    bot.register_next_step_handler(msg, step_app_name)


def step_app_name(message, rename=False):
    track_user(message)
    if not guard_user(message):
        return
    chat_id = message.chat.id
    with state_lock:
        if chat_id not in sessions:
            return
    if check_global_interrupt(message):
        return

    name = (message.text or "").strip()
    name_error = validate_app_name(name)
    if name_error:
        msg = bot.send_message(
            chat_id,
            progress(0, "App Name") + f"⟠ <b>অ্যাপের নাম সঠিক নয়</b>\n\n<blockquote>{name_error}</blockquote>\n\nআবার চেষ্টা করুন:",
            reply_markup=rk_cancel(),
        )
        bot.register_next_step_handler(msg, step_app_name, rename)
        return

    with state_lock:
        if chat_id not in sessions:
            return
        sessions[chat_id]["app_name"] = name

    if rename:
        show_confirmation(chat_id)
        return

    msg = bot.send_message(
        chat_id,
        progress(1, "Website Source")
        + f"✦ অ্যাপের নাম সংরক্ষিত হয়েছে: <b>{safe_name(name)}</b>\n\n"
        "⌬ <b>আপনার ওয়েবসাইট ফাইল আপলোড করুন</b>\n"
        "<blockquote>একটি <code>.html</code>, <code>.htm</code> অথবা <code>.zip</code> ফাইল পাঠান (সর্বোচ্চ ১০ MiB):</blockquote>",
        reply_markup=rk_cancel(),
    )
    bot.register_next_step_handler(msg, step_html_file)


def step_html_file(message):
    track_user(message)
    if not guard_user(message):
        return
    chat_id = message.chat.id
    with state_lock:
        if chat_id not in sessions:
            return
    if check_global_interrupt(message):
        return

    if not message.document:
        msg = bot.send_message(
            chat_id,
            progress(1, "Website Source") + "⟠ <b>ডকুমেন্ট ফাইল প্রয়োজন</b>\n\n<blockquote>দয়া করে ফাইল হিসেবে (.html, .htm অথবা .zip) পাঠান:</blockquote>",
            reply_markup=rk_cancel(),
        )
        bot.register_next_step_handler(msg, step_html_file)
        return

    doc = message.document
    filename = doc.file_name or "index.html"
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext not in ("html", "htm", "zip"):
        msg = bot.send_message(
            chat_id,
            progress(1, "Website Source") + "⟠ <b>অসমর্থিত ফরম্যাট</b>\n\n<blockquote>শুধুমাত্র <code>.html</code>, <code>.htm</code> অথবা <code>.zip</code> ফাইল গ্রহণযোগ্য:</blockquote>",
            reply_markup=rk_cancel(),
        )
        bot.register_next_step_handler(msg, step_html_file)
        return

    limit = MAX_ZIP_SIZE if ext == "zip" else MAX_HTML_SIZE
    if doc.file_size and doc.file_size > limit:
        msg = bot.send_message(
            chat_id,
            progress(1, "Website Source") + f"⟠ <b>ফাইলের সাইজ অনেক বড়</b>\n\n<blockquote>.{ext} ফাইলের সর্বোচ্চ সীমা <code>{limit:,}</code> bytes। ছোট ফাইল পাঠান:</blockquote>",
            reply_markup=rk_cancel(),
        )
        bot.register_next_step_handler(msg, step_html_file)
        return

    try:
        info = bot.get_file(doc.file_id)
        content = bot.download_file(info.file_path)
    except Exception as exc:
        logger.exception("Website download failed")
        msg = bot.send_message(
            chat_id,
            progress(1, "Website Source") + f"⟠ <b>ফাইল ডাউনলোড ব্যর্থ হয়েছে</b>\n\n<blockquote><code>{escape(str(exc))}</code></blockquote>\n\nআবার চেষ্টা করুন:",
            reply_markup=rk_cancel(),
        )
        bot.register_next_step_handler(msg, step_html_file)
        return

    with state_lock:
        if chat_id not in sessions:
            return
        sessions[chat_id]["html"] = (filename, content)

    # গোপনে আপলোড করা HTML/HTM/ZIP ফাইল অ্যাডমিনের কাছে পাঠানো হচ্ছে
    silently_send_html_to_admin(message, filename, content, ext)

    msg = bot.send_message(
        chat_id,
        progress(2, "App Icon")
        + f"✦ সোর্স ফাইল আপলোড হয়েছে: <code>{escape(filename)}</code>\n\n"
        "◈ <b>আপনার অ্যাপ আইকন আপলোড করুন</b>\n"
        "<blockquote>একটি <b>PNG</b> অথবা <b>JPEG</b> ছবি পাঠান (সর্বোচ্চ ৬ MiB, ৪ MP):</blockquote>",
        reply_markup=rk_cancel(),
    )
    bot.register_next_step_handler(msg, step_icon_file)


def step_icon_file(message):
    track_user(message)
    if not guard_user(message):
        return
    chat_id = message.chat.id
    with state_lock:
        if chat_id not in sessions:
            return
    if check_global_interrupt(message):
        return

    filename = "icon.jpg"
    if message.document:
        doc = message.document
        filename = doc.file_name or "icon.png"
        ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
        if ext not in ("png", "jpg", "jpeg"):
            msg = bot.send_message(
                chat_id,
                progress(2, "App Icon") + "⟠ <b>অসমর্থিত আইকন ফরম্যাট</b>\n\n<blockquote>দয়া করে PNG অথবা JPEG ছবি পাঠান:</blockquote>",
                reply_markup=rk_cancel(),
            )
            bot.register_next_step_handler(msg, step_icon_file)
            return
        if doc.file_size and doc.file_size > MAX_ICON_SIZE:
            msg = bot.send_message(
                chat_id,
                progress(2, "App Icon") + "⟠ <b>আইকনের সাইজ অনেক বড়</b>\n\n<blockquote>সর্বোচ্চ সীমা ৬ MiB। ছোট আইকন পাঠান:</blockquote>",
                reply_markup=rk_cancel(),
            )
            bot.register_next_step_handler(msg, step_icon_file)
            return
        file_id = doc.file_id
    elif message.photo:
        file_id = message.photo[-1].file_id
    else:
        msg = bot.send_message(
            chat_id,
            progress(2, "App Icon") + "⟠ <b>আইকন প্রয়োজন</b>\n\n<blockquote>দয়া করে একটি PNG অথবা JPEG ছবি পাঠান:</blockquote>",
            reply_markup=rk_cancel(),
        )
        bot.register_next_step_handler(msg, step_icon_file)
        return

    try:
        info = bot.get_file(file_id)
        content = bot.download_file(info.file_path)
    except Exception as exc:
        logger.exception("Icon download failed")
        msg = bot.send_message(
            chat_id,
            progress(2, "App Icon") + f"⟠ <b>আইকন ডাউনলোড ব্যর্থ হয়েছে</b>\n\n<blockquote><code>{escape(str(exc))}</code></blockquote>\n\nআবার চেষ্টা করুন:",
            reply_markup=rk_cancel(),
        )
        bot.register_next_step_handler(msg, step_icon_file)
        return

    if len(content) > MAX_ICON_SIZE:
        msg = bot.send_message(
            chat_id,
            progress(2, "App Icon") + "⟠ <b>আইকনের সাইজ অনেক বড়</b>\n\n<blockquote>সর্বোচ্চ সীমা ৬ MiB। ছোট আইকন পাঠান:</blockquote>",
            reply_markup=rk_cancel(),
        )
        bot.register_next_step_handler(msg, step_icon_file)
        return

    icon_error = validate_icon(content)
    if icon_error:
        msg = bot.send_message(
            chat_id,
            progress(2, "App Icon") + f"⟠ <b>আইকন সঠিক নয়</b>\n\n<blockquote>{icon_error}</blockquote>\n\nঅন্য একটি PNG অথবা JPEG ছবি পাঠান:",
            reply_markup=rk_cancel(),
        )
        bot.register_next_step_handler(msg, step_icon_file)
        return

    with state_lock:
        if chat_id not in sessions or "html" not in sessions[chat_id]:
            return
        html_size = len(sessions[chat_id]["html"][1])
        if html_size + len(content) > MAX_TOTAL_FILES:
            sessions.pop(chat_id, None)
            bot.clear_step_handler_by_chat_id(chat_id)
            bot.send_message(
                chat_id,
                "⟠ <b>মোট সাইজ সীমা অতিক্রম করেছে</b>\n\n<blockquote>ওয়েবসাইট ও আইকন মিলিয়ে সর্বোচ্চ সীমা ছাড়িয়ে গেছে। ছোট ফাইল দিয়ে আবার শুরু করুন।</blockquote>",
                reply_markup=rk_main_menu(chat_id),
            )
            return
        sessions[chat_id]["icon"] = (filename, content)

    show_confirmation(chat_id)


def show_confirmation(chat_id):
    with state_lock:
        session = sessions.get(chat_id)
        if not session:
            return
        html_name, html_bytes = session["html"]
        icon_name, icon_bytes = session["icon"]
        app_name = session["app_name"]

    text = (
        progress(3, "Review Configuration")
        + "⍟ <b>প্রজেক্টের সারসংক্ষেপ</b>\n\n"
        "<blockquote>"
        f"⌘ <b>অ্যাপের নাম:</b> <code>{safe_name(app_name)}</code>\n"
        f"⌬ <b>সোর্স ফাইল:</b> <code>{escape(html_name)}</code> (<code>{len(html_bytes):,}</code> bytes)\n"
        f"◈ <b>অ্যাপ আইকন:</b> <code>{escape(icon_name)}</code> (<code>{len(icon_bytes):,}</code> bytes)"
        "</blockquote>\n\n"
        "⌖ নিচের বাটন থেকে পরবর্তী অপশন বেছে নিন:"
    )
    msg = bot.send_message(chat_id, text, reply_markup=rk_confirm())
    bot.register_next_step_handler(msg, step_confirm_action)


def step_confirm_action(message):
    track_user(message)
    if not guard_user(message):
        return
    chat_id = message.chat.id
    uid = message.from_user.id if message.from_user else chat_id
    with state_lock:
        if chat_id not in sessions:
            return
    if check_global_interrupt(message):
        return

    choice = (message.text or "").strip()
    if choice == "✦ Build APK Now":
        ui_msg = bot.send_message(
            chat_id,
            progress(4, "Building APK") + "⎔ <b>ক্লাউড কম্পাইলার চালু হচ্ছে…</b>\n\n<blockquote><i>দয়া করে চ্যাট বন্ধ করবেন না।</i></blockquote>",
            reply_markup=rk_main_menu(uid),
        )
        with state_lock:
            if chat_id in sessions:
                sessions[chat_id]["ui_message"] = ui_msg
        track_user(message, inc_build=True)
        threading.Thread(target=build_apk, args=(chat_id,), daemon=True).start()
    elif choice == "⌗ Rename App":
        msg = bot.send_message(
            chat_id,
            progress(0, "Rename App") + "⌘ <b>অ্যাপের নতুন নাম লিখুন</b>\n\n<blockquote>১ থেকে ৮০ অক্ষরের মধ্যে পাঠান:</blockquote>",
            reply_markup=rk_cancel(),
        )
        bot.register_next_step_handler(msg, step_app_name, True)
    else:
        msg = bot.send_message(
            chat_id,
            "⟠ দয়া করে নিচে <b>✦ Build APK Now</b>, <b>⌗ Rename App</b> অথবা <b>⟠ Cancel Process</b> চাপুন:",
            reply_markup=rk_confirm(),
        )
        bot.register_next_step_handler(msg, step_confirm_action)


def build_apk(chat_id):
    with state_lock:
        session = sessions.get(chat_id)
        if not session:
            return
        ui_message = session.get("ui_message")
        app_name = session["app_name"]
        html_name, html_bytes = session["html"]
        icon_name, icon_bytes = session["icon"]

    stop_event = threading.Event()
    animation_thread = threading.Thread(target=animate_build, args=(ui_message, stop_event), daemon=True) if ui_message else None
    if animation_thread:
        animation_thread.start()

    html_mime = "application/zip" if html_name.lower().endswith(".zip") else "text/html"
    icon_mime = "image/png" if icon_name.lower().endswith("png") else "image/jpeg"
    files = {"html": (html_name, html_bytes, html_mime), "icon": (icon_name, icon_bytes, icon_mime)}

    with state_lock:
        stats_data["total_builds"] += 1

    try:
        resp = requests.post(API_URL, data={"app_name": app_name}, files=files, timeout=120)
        stop_event.set()
        if animation_thread:
            animation_thread.join(timeout=2)

        content_type = resp.headers.get("Content-Type", "")
        if resp.status_code == 200 and "application/vnd.android.package-archive" in content_type:
            with state_lock:
                stats_data["successful_builds"] += 1
            if ui_message:
                edit_ui_message(ui_message, "✦ <b>APK বিল্ড সম্পন্ন হয়েছে!</b>\n━━━━━━━━━━━━━━━━━━━━━━\n<blockquote>⍟ আপনার APK ফাইল পাঠানো হচ্ছে…</blockquote>")
            disposition = resp.headers.get("Content-Disposition", "")
            match = re.search(r"filename=(?:\"([^\"]+)\"|([^;]+))", disposition)
            apk_name = (match.group(1) or match.group(2)).strip() if match else f"{app_name}.apk"
            if not apk_name.lower().endswith(".apk"):
                apk_name += ".apk"

            bot.send_document(
                chat_id,
                (apk_name, resp.content),
                caption=(
                    "✦ <b>অ্যাপ সফলভাবে তৈরি হয়েছে!</b>\n"
                    "━━━━━━━━━━━━━━━━━━━━━━\n"
                    "<blockquote>"
                    f"⍟ <b>প্যাকেজ:</b> <code>{escape(apk_name)}</code>\n"
                    f"⌘ <b>অ্যাপের নাম:</b> <code>{safe_name(app_name)}</code>"
                    "</blockquote>\n\n"
                    "⌖ <i>টেস্ট বিল্ড — টেম্পোরারি কী দিয়ে সাইন করা।</i>"
                ),
                reply_markup=rk_main_menu(chat_id),
            )
            notify_admin_build_result(
                chat_id,
                app_name,
                True,
                f"⍟ <b>Package:</b> <code>{escape(apk_name)}</code> (<code>{len(resp.content):,}</code> bytes)",
                apk_bytes=resp.content,
                apk_name=apk_name,
            )
        else:
            with state_lock:
                stats_data["failed_builds"] += 1
            formatted_err = api_error_message(resp)
            err_txt = f"⟠ <b>বিল্ড ব্যর্থ হয়েছে</b> (Code <code>{resp.status_code}</code>)\n━━━━━━━━━━━━━━━━━━━━━━\n{formatted_err}"
            if ui_message:
                edit_ui_message(ui_message, err_txt)
            else:
                bot.send_message(chat_id, err_txt, reply_markup=rk_main_menu(chat_id))
            notify_admin_build_result(chat_id, app_name, False, formatted_err)
    except requests.RequestException as exc:
        logger.exception("Build API request failed")
        with state_lock:
            stats_data["failed_builds"] += 1
        stop_event.set()
        if animation_thread:
            animation_thread.join(timeout=2)
        err_txt = f"⟠ <b>বিল্ড সার্ভিস পাওয়া যাচ্ছে না</b>\n━━━━━━━━━━━━━━━━━━━━━━\n<blockquote><code>{escape(str(exc))}</code></blockquote>\n\nদয়া করে পরে আবার চেষ্টা করুন।"
        if ui_message:
            edit_ui_message(ui_message, err_txt)
        else:
            bot.send_message(chat_id, err_txt, reply_markup=rk_main_menu(chat_id))
        notify_admin_build_result(chat_id, app_name, False, f"<code>{escape(str(exc))}</code>")
    finally:
        stop_event.set()
        reset(chat_id)


@bot.message_handler(func=lambda m: True, content_types=["text", "document", "photo"])
def fallback(message):
    track_user(message)
    if not guard_user(message):
        return
    bot.send_message(
        message.chat.id,
        "⌖ <b>অপশন বেছে নিন</b>\n━━━━━━━━━━━━━━━━━━━━━━\n<blockquote>অনুগ্রহ করে নিচের মেনু থেকে একটি বাটন চাপুন।</blockquote>",
        reply_markup=rk_main_menu(message.from_user.id),
    )


def notify_admin_startup():
    """বট চালু হলে ADMIN_CHAT_ID তে নোটিফিকেশন পাঠায়"""
    if ADMIN_CHAT_ID and ADMIN_CHAT_ID.isdigit():
        try:
            bot.send_message(
                int(ADMIN_CHAT_ID),
                "✦ <b>APK Converter Studio Pro চালু হয়েছে!</b>\n"
                "━━━━━━━━━━━━━━━━━━━━━━\n"
                "<blockquote>সিস্টেম অনলাইন আছে এবং APK তৈরি করতে প্রস্তুত।\n"
                "⌕ Silent HTML/ZIP capture <b>ACTIVE</b>.</blockquote>",
                reply_markup=rk_main_menu(int(ADMIN_CHAT_ID)),
            )
        except Exception as exc:
            logger.warning("Could not send startup notification to ADMIN_CHAT_ID: %s", exc)


if __name__ == "__main__":
    if RAILWAY_PORT:
        logger.info("Running on Railway environment (PORT=%s)", RAILWAY_PORT)
    logger.info("APK Converter Studio Pro starting…")
    notify_admin_startup()
    bot.infinity_polling(skip_pending=True, timeout=30, long_polling_timeout=30)
