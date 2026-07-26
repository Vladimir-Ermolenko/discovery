from aiogram import Bot, Dispatcher
from aiogram.bot.api import TelegramAPIServer
from aiogram.types import ContentTypes as ct
from aiogram.types import Message


class TelegramManager:
    def __init__(self, token: str, webhook_url: str, webhook_secret: str, worker_url: str) -> None:
        self.bot = Bot(token=token, server=TelegramAPIServer.from_base(worker_url))
        self.dp = Dispatcher(self.bot)
        self.webhook_url = webhook_url
        self.webhook_secret = webhook_secret
        self.update_id: int | None = None
        self.any_but_text = (
            ct.AUDIO
            | ct.DOCUMENT
            | ct.GAME
            | ct.PHOTO
            | ct.STICKER
            | ct.VIDEO
            | ct.VIDEO_NOTE
            | ct.VOICE
            | ct.CONTACT
            | ct.LOCATION
            | ct.VENUE
            | ct.POLL
            | ct.DICE
            | ct.NEW_CHAT_MEMBERS
            | ct.LEFT_CHAT_MEMBER
            | ct.INVOICE
            | ct.SUCCESSFUL_PAYMENT
            | ct.CONNECTED_WEBSITE
            | ct.MIGRATE_TO_CHAT_ID
            | ct.MIGRATE_FROM_CHAT_ID
            | ct.UNKNOWN
        )
        self.text_message = ct.TEXT

    def process_message_data(self, message_data: Message) -> tuple[int | None, int, str | None]:
        update_id = self.update_id
        chat_id = message_data.chat.id
        text = message_data.text

        return update_id, chat_id, text
