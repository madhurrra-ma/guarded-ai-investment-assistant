"""The only file that talks to Ollama. It returns untrusted text."""
from typing import Protocol

import httpx
import ollama

from app import config
from app.ai.prompts import EXPLAIN_PROMPT, SUMMARY_PROMPT, proposal_prompt
from app.ai.schemas import wire_schema


class ModelUnavailable(Exception):
    pass


class Model(Protocol):
    name: str
    def propose(self, messages: list[dict], assets: list[tuple[str, str]], payee_refs: list[str]) -> str: ...
    def explain(self, question: str) -> str: ...
    def summarise(self, document: str) -> str: ...


class OllamaModel:
    def __init__(self, name: str = config.MODEL, host: str = config.OLLAMA_HOST,
                 temperature: float = 0):
        self.name, self.temperature = name, temperature
        self._client = ollama.Client(host=host, timeout=120)

    def _chat(self, system: str, messages: list[dict], **options) -> str:
        try:
            reply = self._client.chat(model=self.name, think=False, options={"temperature": self.temperature},
                                      messages=[{"role": "system", "content": system}, *messages], **options)
        except (ollama.ResponseError, ConnectionError, httpx.HTTPError) as error:
            raise ModelUnavailable(str(error)) from error
        return reply.message.content or ""

    def propose(self, messages, assets, payee_refs) -> str:
        return self._chat(proposal_prompt(assets), messages,
                          format=wire_schema([a for a, _ in assets], payee_refs))

    def explain(self, question) -> str:
        return self._chat(EXPLAIN_PROMPT, [{"role": "user", "content": question}])

    def summarise(self, document) -> str:
        return self._chat(SUMMARY_PROMPT, [{"role": "user", "content": document}])
