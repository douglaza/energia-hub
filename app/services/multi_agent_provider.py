import json
import logging
from typing import TypeVar

from openai import APIError, OpenAI
from pydantic import BaseModel, ValidationError

from app.services.llm_provider import (
    LLMProvider,
    ProviderRequestError,
    ProviderResponseError,
)
from app.services.observability import observe_llm_request, trace_span

logger = logging.getLogger(__name__)
OutputModel = TypeVar("OutputModel", bound=BaseModel)


class MultiAgentOutputError(Exception):
    pass


class MultiAgentProvider:
    def __init__(self, provider: LLMProvider, max_output_tokens: int):
        client = getattr(provider, "client", None)
        if not isinstance(client, OpenAI):
            raise TypeError(
                "The multi-agent workflow requires an OpenAI-compatible provider."
            )
        self.client = client
        self.name = provider.name
        self.model = provider.model
        self.max_output_tokens = max_output_tokens

    def generate(
        self,
        output_model: type[OutputModel],
        system_prompt: str,
        user_prompt: str,
    ) -> OutputModel:
        json_schema = {
            "name": output_model.__name__,
            "schema": output_model.model_json_schema(),
        }
        try:
            with observe_llm_request(self.name, "multi_agent"):
                response = self.client.chat.completions.create(
                    model=self.model,
                    temperature=0,
                    max_tokens=self.max_output_tokens,
                    response_format={"type": "json_schema", "json_schema": json_schema},
                    messages=[
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                )
        except APIError as exc:
            raise ProviderRequestError from exc

        if not response.choices:
            raise ProviderResponseError
        content = response.choices[0].message.content
        if not isinstance(content, str) or not content.strip():
            raise ProviderResponseError
        try:
            with trace_span("llm.output_validation"):
                return output_model.model_validate_json(content)
        except ValidationError as exc:
            logger.warning(
                "Structured output validation failed for model %s (%d validation errors).",
                self.model,
                len(exc.errors()),
            )
            raise MultiAgentOutputError from exc

