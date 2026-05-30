import os
from typing import Literal
from dotenv import load_dotenv
from langchain_openai import ChatOpenAI

load_dotenv()


class LLMFactory:

    @staticmethod
    def create_llm(
            type: Literal["chat.completions"] = None,
            model: str = None,
            base_url: str = None,
            api_key: str = None,
    ) -> ChatOpenAI:
        type = type or os.getenv("LLM_TYPE", "chat.completions")
        model = model or os.getenv("LLM_MODEL")
        base_url = base_url or os.getenv("LLM_BASE_URL")
        api_key = api_key or os.getenv("LLM_API_KEY")

        if not api_key or not base_url:
            raise ValueError("LLM_API_KEY and LLM_BASE_URL must be set")

        if type == "chat.completions":
            return ChatOpenAI(
                model=model,
                base_url=base_url,
                api_key=api_key,
                temperature=0.3,
                timeout=30,
                max_tokens=1024,
                streaming=True,
            )
        else:
            raise ValueError(f"Invalid type: {type}")
