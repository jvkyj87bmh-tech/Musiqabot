"""
Musiqa qidiruvchi Telegram bot (@oxang_24 kanali uchun)

Imkoniyatlar:
  - Majburiy obuna (@oxang_24)
  - Ovozli xabar / audio / video / dumaloq video -> musiqani aniqlaydi (Shazam)
  - Matn (qo'shiq nomi yoki qo'shiq so'zlari) -> qidiradi
  - Topilgan musiqani MP3 qilib yuboradi
"""
import asyncio
import logging
import os
import subprocess
import tempfile
import uuid

import yt_dlp
from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ChatMemberStatus
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    CallbackQuery,
    FSInputFile,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)
from shazamio import Shazam

# ================== SOZLAMALAR ==================
BOT_TOKEN = os.getenv("BOT_TOKEN", "BU_YERGA_BOT_TOKEN")  # @BotFather'dan olingan
CHANNEL = "@oxang_24"
MAX_DURATION = 600          # soniya (10 daqiqadan uzun treklar yuklanmaydi)
MAX_TG_FILE = 20 * 1024 * 1024  # Telegram bot yuklab olish limiti (20 MB)
RESULTS = 5                 # qidiruvda nechta natija ko'rsatiladi
# ================================================

logging.basicConfig(level=logging.INFO)
dp = Dispatcher()
shazam = Shazam()
sem = asyncio.Semaphore(3)  # bir vaqtda ko'pi bilan 3 ta og'ir ish


# ---------- Obunani tekshirish ----------
async def is_subscribed(bot: Bot, user_id: int) -> bool:
    try:
        m = await bot.get_chat_member(CHANNEL, user_id)
        return m.status in (
            ChatMemberStatus.MEMBER,
            ChatMemberStatus.ADMINISTRATOR,
            ChatMemberStatus.CREATOR,
        )
    except Exception as e:
        logging.warning("Obuna tekshirishda xato: %s", e)
        return False


def sub_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="📢 Kanalga obuna bo'lish",
                                  url=f"https://t.me/{CHANNEL.lstrip('@')}")],
            [InlineKeyboardButton(text="✅ Tekshirish", callback_data="check_sub")],
        ]
    )


async def require_sub(message: Message, bot: Bot) -> bool:
    if await is_subscribed(bot, message.from_user.id):
        return True
    await message.answer(
        f"❌ Botdan foydalanish uchun {CHANNEL} kanaliga obuna bo'ling, "
        "so'ng «Tekshirish» tugmasini bosing.",
        reply_markup=sub_keyboard(),
    )
    return False


# ---------- Yordamchi funksiyalar ----------
def yt_search(query: str, n: int = RESULTS) -> list[dict]:
    opts = {"quiet": True, "extract_flat": True, "skip_download": True}
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(f"ytsearch{n}:{query}", download=False)
    out = []
    for e in info.get("entries", []):
        if not e or not e.get("id"):
            continue
        out.append({
            "id": e["id"],
            "title": e.get("title") or "Nomsiz",
            "duration": e.get("duration") or 0,
        })
    return out


def yt_download_mp3(video_id: str, folder: str) -> tuple[str, str]:
    opts = {
        "format": "bestaudio/best",
        "outtmpl": os.path.join(folder, "%(id)s.%(ext)s"),
        "quiet": True,
        "noplaylist": True,
        "postprocessors": [{
            "key": "FFmpegExtractAudio",
            "preferredcodec": "mp3",
            "preferredquality": "192",
        }],
    }
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(f"https://www.youtube.com/watch?v={video_id}",
                                download=True)
    return os.path.join(folder, f"{video_id}.mp3"), info.get("title", "Musiqa")


def to_short_mp3(src: str, dst: str) -> None:
    """Istalgan audio/videoni qisqa mono MP3 ga aylantiradi (Shazam uchun)."""
    subprocess.run(
        ["ffmpeg", "-y", "-i", src, "-vn", "-ac", "1", "-ar", "44100",
         "-t", "25", dst],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )


def results_keyboard(items: list[dict]) -> InlineKeyboardMarkup:
    rows = []
    for i, it in enumerate(items, 1):
        d = it["duration"]
        dur = f"{int(d // 60)}:{int(d % 60):02d}" if d else "?"
        title = it["title"][:45]
        rows.append([InlineKeyboardButton(
            text=f"{i}. {title} [{dur}]", callback_data=f"dl:{it['id']}")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def show_results(message: Message, query: str, header: str = "") -> None:
    items = await asyncio.to_thread(yt_search, query)
    if not items:
        await message.answer("😔 Hech narsa topilmadi. Boshqacha yozib ko'ring.")
        return
    await message.answer(
        f"{header}🎵 Natijalar — kerakli birini tanlang:",
        reply_markup=results_keyboard(items),
    )


# ---------- Handlerlar ----------
@dp.message(CommandStart())
async def start(message: Message, bot: Bot):
    if not await require_sub(message, bot):
        return
    await message.answer(
        "👋 Salom! Men musiqa qidiruvchi botman.\n\n"
        "Menga yuboring:\n"
        "🎤 Ovozli xabar (musiqa yangrayotganini yozib)\n"
        "🎬 Qisqa video yoki audio\n"
        "✍️ Qo'shiq nomi, ijrochi yoki qo'shiq so'zlaridan bir qism\n\n"
        "Men uni topib, MP3 qilib beraman 🎧"
    )


@dp.message(Command("help"))
async def help_cmd(message: Message, bot: Bot):
    await start(message, bot)


@dp.callback_query(F.data == "check_sub")
async def check_sub(call: CallbackQuery, bot: Bot):
    if await is_subscribed(bot, call.from_user.id):
        await call.message.edit_text(
            "✅ Rahmat! Endi musiqa nomi yozing yoki audio/video yuboring.")
    else:
        await call.answer("Siz hali obuna bo'lmagansiz!", show_alert=True)


@dp.message(F.text & ~F.text.startswith("/"))
async def on_text(message: Message, bot: Bot):
    if not await require_sub(message, bot):
        return
    wait = await message.answer("🔎 Qidiryapman...")
    try:
        await show_results(message, message.text.strip())
    except Exception as e:
        logging.exception(e)
        await message.answer("⚠️ Qidirishda xatolik. Keyinroq urinib ko'ring.")
    finally:
        await wait.delete()


@dp.message(F.voice | F.audio | F.video | F.video_note | F.document)
async def on_media(message: Message, bot: Bot):
    if not await require_sub(message, bot):
        return

    media = (message.voice or message.audio or message.video
             or message.video_note or message.document)
    if message.document and not (message.document.mime_type or "").startswith(
            ("audio/", "video/")):
        await message.answer("Iltimos, audio yoki video yuboring.")
        return
    if media.file_size and media.file_size > MAX_TG_FILE:
        await message.answer("⚠️ Fayl katta (20 MB dan oshmasin). Qisqaroq qismini yuboring.")
        return

    wait = await message.answer("🎧 Musiqani aniqlayapman...")
    async with sem:
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "in")
            dst = os.path.join(tmp, "out.mp3")
            try:
                await bot.download(media, destination=src)
                await asyncio.to_thread(to_short_mp3, src, dst)
                result = await shazam.recognize(dst)
            except Exception as e:
                logging.exception(e)
                await wait.edit_text("⚠️ Faylni o'qib bo'lmadi. Boshqa qism yuborib ko'ring.")
                return

    track = (result or {}).get("track")
    if not track:
        await wait.edit_text(
            "😔 Musiqa aniqlanmadi. Shovqinsiz, 10–20 soniyalik aniqroq qism "
            "yuboring yoki qo'shiq so'zlarini yozing.")
        return

    title, artist = track.get("title", ""), track.get("subtitle", "")
    await wait.delete()
    try:
        await show_results(message, f"{artist} - {title}",
                           header=f"✅ Topildi: <b>{artist} — {title}</b>\n\n")
    except Exception as e:
        logging.exception(e)
        await message.answer(f"✅ Topildi: {artist} — {title}\nLekin yuklab bo'lmadi.")


@dp.callback_query(F.data.startswith("dl:"))
async def download(call: CallbackQuery, bot: Bot):
    if not await is_subscribed(bot, call.from_user.id):
        await call.answer(f"Avval {CHANNEL} kanaliga obuna bo'ling!", show_alert=True)
        return

    video_id = call.data.split(":", 1)[1]
    await call.answer("⏳ Yuklanmoqda...")
    status = await call.message.answer("⏳ MP3 tayyorlanyapti, biroz kuting...")

    async with sem:
        with tempfile.TemporaryDirectory() as tmp:
            try:
                meta = await asyncio.to_thread(
                    lambda: yt_dlp.YoutubeDL({"quiet": True}).extract_info(
                        f"https://www.youtube.com/watch?v={video_id}", download=False))
                if (meta.get("duration") or 0) > MAX_DURATION:
                    await status.edit_text("⚠️ Bu trek juda uzun (10 daqiqadan ortiq).")
                    return
                path, title = await asyncio.to_thread(yt_download_mp3, video_id, tmp)
                if os.path.getsize(path) > 49 * 1024 * 1024:
                    await status.edit_text("⚠️ Fayl 50 MB dan katta, yuborib bo'lmaydi.")
                    return
                await call.message.answer_audio(
                    FSInputFile(path), title=title,
                    caption=f"🎵 {title}\n\n📢 {CHANNEL}")
                await status.delete()
            except Exception as e:
                logging.exception(e)
                await status.edit_text("⚠️ Yuklashda xatolik. Boshqa natijani tanlab ko'ring.")


async def main():
    bot = Bot(BOT_TOKEN, default=DefaultBotProperties(parse_mode="HTML"))
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
