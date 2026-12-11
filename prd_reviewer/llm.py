import json
import os
import re
from typing import Any, Optional, Protocol

DEFAULT_BASE_URL = "https://api.groq.com/openai/v1"
DEFAULT_FAST_MODEL = "openai/gpt-oss-20b"
DEFAULT_REASONING_MODEL = "openai/gpt-oss-120b"


class LLMClient(Protocol):
    """Minimal protocol for calling an LLM, enabling dependency injection in tests."""

    def complete_json(
        self,
        system_prompt: str,
        user_prompt: str,
        model: Optional[str] = None,
        temperature: float = 0.0,
    ) -> Any:
        ...


def extract_json_payload(raw_text: str) -> Any:
    """Parse JSON from an LLM response, tolerating markdown fences or brief surrounding prose."""
    text = raw_text.strip()

    # Strip ```json ... ``` or ``` ... ``` fences
    fence_match = re.search(r"```(?:json)?\s*([\s\S]*?)```", text, re.IGNORECASE)
    if fence_match:
        text = fence_match.group(1).strip()

    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    # Fallback: locate the outermost JSON array or object
    first_bracket = text.find("[")
    first_brace = text.find("{")
    candidates = [i for i in (first_bracket, first_brace) if i != -1]
    if not candidates:
        raise ValueError(f"No JSON object or array found in model response: {raw_text[:200]}")

    start = min(candidates)
    opener = text[start]
    closer = "]" if opener == "[" else "}"
    end = text.rfind(closer)
    if end == -1 or end <= start:
        raise ValueError(f"Unterminated JSON payload in model response: {raw_text[:200]}")

    return json.loads(text[start : end + 1])


class GroqOpenAIClient:
    """Lazy-initialized Groq / OpenAI-compatible chat completions client."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        default_model: Optional[str] = None,
    ) -> None:
        self._api_key = api_key
        self._base_url = base_url
        self._default_model = default_model
        self._client: Any = None

    def _ensure_client(self) -> Any:
        if self._client is not None:
            return self._client

        try:
            from dotenv import load_dotenv

            load_dotenv()
        except ImportError:
            pass

        api_key = self._api_key or os.environ.get("GROQ_API_KEY") or os.environ.get("OPENAI_API_KEY")
        if not api_key:
            raise RuntimeError(
                "Missing API key: set GROQ_API_KEY (or OPENAI_API_KEY) in your environment or .env file."
            )

        base_url = self._base_url or os.environ.get("PRD_REVIEWER_BASE_URL", DEFAULT_BASE_URL)
        from openai import OpenAI

        self._client = OpenAI(api_key=api_key, base_url=base_url)
        return self._client

    def complete_json(
        self,
        system_prompt: str,
        user_prompt: str,
        model: Optional[str] = None,
        temperature: float = 0.0,
    ) -> Any:
        client = self._ensure_client()
        chosen_model = model or self._default_model or os.environ.get(
            "PRD_REVIEWER_MODEL", DEFAULT_FAST_MODEL
        )
        response = client.chat.completions.create(
            model=chosen_model,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            temperature=temperature,
        )
        raw_text = (response.choices[0].message.content or "").strip()
        return extract_json_payload(raw_text)


def get_default_client() -> GroqOpenAIClient:
    return GroqOpenAIClient()


def get_fast_model() -> str:
    return os.environ.get("PRD_REVIEWER_MODEL", DEFAULT_FAST_MODEL)


def get_reasoning_model() -> str:
    return os.environ.get("PRD_REVIEWER_REASONING_MODEL", DEFAULT_REASONING_MODEL)
