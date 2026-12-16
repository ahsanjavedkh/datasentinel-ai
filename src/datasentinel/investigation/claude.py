"""Claude-backed investigator: one Messages API call per product.

The answer is constrained to a JSON schema (structured outputs) and validated
again with Pydantic. Server-side `fallbacks: "default"` lets the API re-run a
declined request on Anthropic's recommended fallback model; a refusal that
survives it, an API error or an invalid answer raises InvestigationError, and
the engine then uses the built-in playbook for that product.

Credentials: the SDK reads ANTHROPIC_API_KEY (or an `ant auth login` profile)
from the environment. DataSentinel never logs, prints or stores them.
"""

from __future__ import annotations

import json
from typing import Any, Literal

from pydantic import ValidationError

from datasentinel.config.models import InvestigationConfig
from datasentinel.investigation.models import Explanation, InvestigationError, ProductCase
from datasentinel.investigation.prompt import ANSWER_SCHEMA, SYSTEM_PROMPT, user_message

FALLBACK_BETA = "server-side-fallback-2026-07-01"
MAX_TOKENS = 16000


def make_client(config: InvestigationConfig, api_key: str | None = None) -> Any:
    """An Anthropic client with DataSentinel's timeout. Imported lazily."""
    try:
        import anthropic
    except ImportError as exc:  # pragma: no cover - dependency is declared
        raise InvestigationError("the 'anthropic' package is not installed",
                                 fatal=True) from exc
    return anthropic.Anthropic(api_key=api_key, timeout=config.timeout_seconds, max_retries=2)


class ClaudeInvestigator:
    source: Literal["claude"] = "claude"

    def __init__(self, config: InvestigationConfig, client: Any) -> None:
        self._config = config
        self._client = client
        self.model: str | None = config.model

    def _request(self, case: ProductCase) -> Any:
        import anthropic

        try:
            return self._client.beta.messages.create(
                model=self._config.model,
                max_tokens=MAX_TOKENS,
                betas=[FALLBACK_BETA],
                fallbacks="default",
                system=SYSTEM_PROMPT,
                messages=[{"role": "user", "content": user_message(case)}],
                output_config={
                    "effort": self._config.effort,
                    "format": {"type": "json_schema", "schema": ANSWER_SCHEMA},
                },
            )
        except anthropic.AuthenticationError as exc:
            raise InvestigationError("Claude rejected the API key (401)", fatal=True) from exc
        except anthropic.PermissionDeniedError as exc:
            raise InvestigationError("the API key may not use this model (403)",
                                     fatal=True) from exc
        except anthropic.NotFoundError as exc:
            raise InvestigationError(f"unknown model '{self._config.model}' (404)",
                                     fatal=True) from exc
        except anthropic.BadRequestError as exc:
            raise InvestigationError(f"Claude rejected the request (400): {exc.message}") from exc
        except anthropic.RateLimitError as exc:
            raise InvestigationError("Claude rate limit reached after retries (429)") from exc
        except anthropic.APIStatusError as exc:
            raise InvestigationError(f"Claude API error ({exc.status_code})") from exc
        except anthropic.APITimeoutError as exc:
            raise InvestigationError("Claude did not answer in time") from exc
        except anthropic.APIConnectionError as exc:
            raise InvestigationError("cannot reach the Claude API", fatal=True) from exc
        except anthropic.AnthropicError as exc:
            raise InvestigationError(f"Claude SDK error ({type(exc).__name__})",
                                     fatal=True) from exc
        except TypeError as exc:
            # Raised by the SDK before sending when no API key or sign-in is found.
            if "authentication" not in str(exc).lower():
                raise
            raise InvestigationError(
                "no Claude credentials found (set ANTHROPIC_API_KEY or run `ant auth login`)",
                fatal=True) from exc

    def explain(self, case: ProductCase) -> Explanation:
        response = self._request(case)
        stop = getattr(response, "stop_reason", None)
        if stop == "refusal":
            raise InvestigationError("Claude declined to answer for this product")
        if stop == "max_tokens":
            raise InvestigationError("Claude's answer was cut off (max_tokens)")
        text = next((b.text for b in response.content if getattr(b, "type", None) == "text"),
                    None)
        if not text:
            raise InvestigationError("Claude returned no answer text")
        try:
            explanation = Explanation.model_validate(json.loads(text))
        except (ValueError, ValidationError) as exc:
            raise InvestigationError("Claude's answer did not match the expected format") from exc
        self.model = getattr(response, "model", None) or self._config.model
        return explanation
