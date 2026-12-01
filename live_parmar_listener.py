import asyncio
import logging
import sqlite3
import re
import unicodedata
from pathlib import Path

import config
from telethon import TelegramClient, events
from telethon.errors import FloodWaitError
from telethon.tl.types import MessageMediaWebPage

SOURCE_ID = config.SOURCE_CHAT_ID
DESTINATION = "prarhambh"
BASE_DIR = config.BASE_DIR

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
    handlers=[
        logging.FileHandler(config.DOWNLOAD_DIR / "live_parmar_copy.log"),
        logging.StreamHandler()
    ]
)

db = sqlite3.connect(config.DOWNLOAD_DIR / "live_parmar_copy.db")
db.execute("""
    CREATE TABLE IF NOT EXISTS copied (
        source_id INTEGER PRIMARY KEY,
        destination_id INTEGER,
        copied_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
""")
db.commit()

client = TelegramClient(
    str(config.DOWNLOAD_DIR / config.SESSION_NAME),
    config.API_ID,
    config.API_HASH
)


def clean_caption(text):
    if not text:
        return None

    kept = []

    for line in text.splitlines():
        normalized = unicodedata.normalize("NFKD", line).casefold()
        normalized = re.sub(r"\s+", " ", normalized).strip()

        if re.match(r"^extracted\s*by\s*:", normalized):
            logging.info("Removed EXTRACTED BY caption line")
            continue

        kept.append(line)

    result = "\n".join(kept).strip()
    return result or None


async def copy_message(message, source, destination):
    if message.action:
        return

    if not message.message and not message.media:
        return

    exists = db.execute(
        "SELECT 1 FROM copied WHERE source_id=?",
        (message.id,)
    ).fetchone()

    if exists:
        logging.info("Already copied, skipping source %s", message.id)
        return

    while True:
        try:
            caption = clean_caption(message.message)

            if message.media and not isinstance(message.media, MessageMediaWebPage):
                sent = await client.send_file(
                    destination,
                    message.media,
                    caption=caption,
                    parse_mode=None
                )
            else:
                sent = await client.send_message(
                    destination,
                    caption,
                    parse_mode=None
                )

            if isinstance(sent, list):
                sent = sent[0]

            db.execute(
                "INSERT OR IGNORE INTO copied "
                "(source_id, destination_id) VALUES (?, ?)",
                (message.id, sent.id)
            )
            db.commit()

            logging.info(
                "LIVE COPIED source %s -> destination %s",
                message.id,
                sent.id
            )
            return

        except FloodWaitError as error:
            logging.warning("FloodWait: %s seconds", error.seconds)
            await asyncio.sleep(error.seconds + 2)

        except Exception:
            logging.exception("Copy failed for source %s", message.id)
            return


async def main():
    await client.start()

    source = await client.get_entity(SOURCE_ID)
    destination = await client.get_entity(DESTINATION)

    logging.info("LIVE LISTENER STARTED")
    logging.info("SOURCE: %s", getattr(source, "title", SOURCE_ID))
    logging.info("DESTINATION: %s", DESTINATION)
    logging.info("EXTRACTED BY caption filter: ENABLED")

    @client.on(events.NewMessage(chats=source))
    async def handler(event):
        await copy_message(event.message, source, destination)

    await client.run_until_disconnected()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logging.info("Listener stopped")
    finally:
        db.close()
