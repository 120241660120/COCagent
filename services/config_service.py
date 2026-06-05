import os
from pathlib import Path
import yaml

CONFIG_PATH = Path(__file__).parent.parent / "configs" / "model.yaml"

_config = None


def load_config() -> dict:
    global _config
    if _config is not None:
        return _config

    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        _config = yaml.safe_load(f)

    for key in ["model", "base_url", "api_key"]:
        if _config["model"].get(key) is None:
            _config["model"][key] = os.getenv(f"LLM_{key.upper()}")

    return _config
