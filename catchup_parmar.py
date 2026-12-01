import asyncio
import sqlite3
import logging
import re
import unicodedata
from pathlib import Path

import config
from telethon import TelegramClient
from telethon.errors import FloodWaitError, FileReferenceExpiredError
from telethon.tl.types import MessageMediaWebPage

BASE = config.DOWNLOAD_DIR
DB_PATH = BASE / "live_parmar_copy.db"
SOURCE_ID = config.SOURCE_CHAT_ID
DESTINATION = "prarhambh"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s"
)

def clean_caption(text):
    if not text:
        return None

    kept = []
    for line in text.splitlines():
        normalized = unicodedata.normalize("NFKD", line).casefold()
        normalized = re.sub(r"\s+", " ", normalized).strip()

        if re.match(r"^extracted\s*by\s*:", normalized):
            logging.info("Removed EXTRACTED BY caption")
            continue

        kept.append(line)

    return "\n".join(kept).strip() or None


async def main():
    db = sqlite3.connect(DB_PATH)

    db.execute("""
        CREATE TABLE IF NOT EXISTS copied (
            source_id INTEGER PRIMARY KEY,
            destination_id INTEGER,
            copied_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    db.commit()

    row = db.execute(
        "SELECT MAX(source_id) FROM copied"
    ).fetchone()

    last_id = row[0] or 0
    logging.info("Resuming after source message ID: %s", last_id)

    client = TelegramClient(
        str(BASE / config.SESSION_NAME),
        config.API_ID,
        config.API_HASH
    )

    await client.start()

    try:
        source = await client.get_entity(SOURCE_ID)
        destination = await client.get_entity(DESTINATION)

        copied = 0
        skipped = 0

        async for msg in client.iter_messages(
            source,
            min_id=last_id,
            reverse=True
        ):
            if msg.action or (not msg.message and not msg.media):
                skipped += 1
                continue

            exists = db.execute(
                "SELECT 1 FROM copied WHERE source_id=?",
                (msg.id,)
            ).fetchone()

            if exists:
                skipped += 1
                continue

            refreshed_once = False
            while True:
                try:
                    caption = clean_caption(msg.message)

                    if msg.media and not isinstance(msg.media, MessageMediaWebPage):
                        sent = await client.send_file(
                            destination,
                            msg.media,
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
                        (msg.id, sent.id)
                    )
                    db.commit()

                    copied += 1
                    logging.info(
                        "CATCHUP COPIED source %s -> destination %s",
                        msg.id, sent.id
                    )
                    break

                except FileReferenceExpiredError:
                    if refreshed_once:
                        raise
                    logging.warning("Refreshing expired media reference for source %s", msg.id)
                    fresh_msg = await client.get_messages(source, ids=msg.id)
                    if not fresh_msg:
                        raise
                    msg = fresh_msg
                    refreshed_once = True

                except FloodWaitError as e:
                    logging.warning("FloodWait: %s seconds", e.seconds)
                    await asyncio.sleep(e.seconds + 2)

        logging.info(
            "CATCHUP FINISHED | Copied=%s Skipped=%s",
            copied, skipped
        )

    finally:
        await client.disconnect()
        db.close()


if __name__ == "__main__":
    asyncio.run(main())
