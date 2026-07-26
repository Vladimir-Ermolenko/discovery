from pathlib import Path
from typing import Any

import yaml


class ConfigReader:
    def __init__(self, config_rel_path: str) -> None:
        self.config_path = Path(__file__).parent.parent.joinpath(config_rel_path)

    def get_config(self) -> dict[str, Any]:
        with open(self.config_path) as config_file:
            config: dict[str, Any] = yaml.safe_load(config_file)
        return config
