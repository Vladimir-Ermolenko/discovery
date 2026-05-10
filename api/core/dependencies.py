from datetime import datetime

from utils.config_reader import ConfigReader
from utils.logging_configurator import LoggingConfigurator
from utils.session_manager import SessionManager

from telegram.telegram_manager import TelegramManager
from chatgpt.chatgpt_manager import ChatGPTManager
from tourvisor.tourvisor_manager import TourvisorManager

config = ConfigReader(config_rel_path="api/core/config.yaml").get_config()
logger = LoggingConfigurator.get_logger(
    log_rel_path=config.get("LOG_REL_PATH"), log_file_name="info.log"
)

tg_manager = TelegramManager(
    token=config.get("TOKEN_TELEGRAM"),
    webhook_url=config.get("WEBHOOK_URL_TG"),
    webhook_secret=config.get("WEBHOOK_SECRET"),
    worker_url=config.get("WORKER_URL"),
)
chatgpt_manager = ChatGPTManager(
    url=config.get("CHATGPT_URL"),
    org_key=config.get("ORG_KEY_CHATGPT"),
    api_key=config.get("API_KEY_CHATGPT"),
    instructions_main=config.get("INSTRUCTIONS").replace(
        "DATE_PLACEHOLDER", f"{datetime.now().date()}"
    ),
    instructions_services=config.get("INSTRUCTIONS_SERVICES"),
)
tourvisor_manager = TourvisorManager(
    search_url=config.get("TOURVISOR_SEARCH_URL"),
    result_url=config.get("TOURVISOR_RESULT_URL"),
    login=config.get("TOURVISOR_LOGIN"),
    password=config.get("TOURVISOR_PASSWORD"),
    web_search_url=config.get("TOURVISOR_WEB_SEARCH_URL"),
    web_login=config.get("TOURVISOR_WEB_LOGIN"),
    web_password=config.get("TOURVISOR_WEB_PASSWORD"),
    dict_rel_path=config.get("TOURVISOR_DICT_REL_PATH"),
)

session_manager = SessionManager()


class InternalServerError(Exception):
    pass


class UnprocessableEntityError(Exception):
    pass
