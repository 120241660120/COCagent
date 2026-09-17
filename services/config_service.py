import os
from pathlib import Path
import yaml

CONFIG_PATH = Path(__file__).parent.parent / "configs" / "model.yaml"
# _file__ 是当前文件的路径。
# .parent 两次上溯，得到项目根目录（假设当前模块位于 项目根目录/某个子包/ 下）。
# 然后拼接 configs/model.yaml，得到绝对路径。

_config = None
# 本质声明
# 写在模块最外面，即模块被导入，就会自动加载

def load_config() -> dict:
    global _config
    # 在python，给变量赋值就表示这是个局部变量，除非你用global声明这是个全局变量
    if _config is not None:
        return _config

    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        _config = yaml.safe_load(f)

    for key in ["model", "base_url", "api_key"]:
        if _config["model"].get(key) is None:
            _config["model"][key] = os.getenv(f"LLM_{key.upper()}")

    return _config
