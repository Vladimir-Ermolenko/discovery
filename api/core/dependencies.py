from datetime import datetime

from chatgpt.chatgpt_manager import ChatGPTManager
from telegram.telegram_manager import TelegramManager
from tourvisor.tourvisor_manager import TourvisorManager
from utils.config_reader import ConfigReader
from utils.logging_configurator import LoggingConfigurator
from utils.session_manager import SessionManager

config = ConfigReader(config_rel_path="api/core/config.yaml").get_config()
logger = LoggingConfigurator.get_logger(
    log_rel_path=config["LOG_REL_PATH"], log_file_name="info.log"
)

tg_manager = TelegramManager(
    token=config["TOKEN_TELEGRAM"],
    webhook_url=config["WEBHOOK_URL_TG"],
    webhook_secret=config["WEBHOOK_SECRET"],
    worker_url=config["WORKER_URL"],
)
chatgpt_manager = ChatGPTManager(
    org_key=config["ORG_KEY_CHATGPT"],
    api_key=config["API_KEY_CHATGPT"],
    instructions_main=config["INSTRUCTIONS"].replace(
        "DATE_PLACEHOLDER", f"{datetime.now().date()}"
    ),
    instructions_services=config["INSTRUCTIONS_SERVICES"],
)
tourvisor_manager = TourvisorManager(
    search_url=config["TOURVISOR_SEARCH_URL"],
    result_url=config["TOURVISOR_RESULT_URL"],
    login=config["TOURVISOR_LOGIN"],
    password=config["TOURVISOR_PASSWORD"],
    web_search_url=config["TOURVISOR_WEB_SEARCH_URL"],
    web_login=config["TOURVISOR_WEB_LOGIN"],
    web_password=config["TOURVISOR_WEB_PASSWORD"],
    cart_url=config.get(
        "TOURVISOR_CART_URL", "https://tourvisor.ru/xml/cart2.php"
    ),
    manager_id=int(config.get("TOURVISOR_MANAGER_ID", 0)),
    selection_referrer=config.get("TOURVISOR_SELECTION_REFERRER", "https://dscv.ru/"),
    dict_rel_path=config["TOURVISOR_DICT_REL_PATH"],
)

session_manager = SessionManager()


class InternalServerError(Exception):
    pass


class UnprocessableEntityError(Exception):
    pass
