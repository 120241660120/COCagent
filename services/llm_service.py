import os
from dotenv import load_dotenv
from langchain_openai import ChatOpenAI
from services.config_service import load_config

load_dotenv()


class LLMFactory:

    @staticmethod
    def create_llm() -> ChatOpenAI:
        config = load_config()
        model = config["model"]
        gen = config["generation"]

        if not model["api_key"] or not model["base_url"]:
            raise ValueError("LLM_API_KEY and LLM_BASE_URL must be set")

        return ChatOpenAI(
            model=model["model"],
            base_url=model["base_url"],
            api_key=model["api_key"],
            temperature=gen.get("temperature", 0.3),
            timeout=gen.get("timeout", 30),
            max_tokens=gen.get("max_tokens", 1024),
            streaming=gen.get("streaming", True),
            max_retries=3,  # 502/503 等临时错误自动重试
        )
