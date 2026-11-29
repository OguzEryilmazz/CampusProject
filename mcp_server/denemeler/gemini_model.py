import os

from google import genai


class GeminiModel:
    """GEMINI_API_KEY ortam değişkenini okur. Anahtar koda, günlüğe ve çıktıya yazılmaz."""

    def __init__(self, model: str | None = None):
        self.model = model or os.environ.get("GEMINI_CHAT_MODEL", "gemini-3.5-flash")
        self._client = genai.Client()  # GEMINI_API_KEY'i kendisi okur

    async def generate(self, contents, config):
        return await self._client.aio.models.generate_content(model=self.model, contents=contents, config=config)
