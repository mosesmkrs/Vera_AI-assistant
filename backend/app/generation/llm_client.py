import json
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass

import httpx

from app.config import settings
from app.generation.prompt import (
    CLARIFICATION_PROMPT,
    RESOLVE_CLARIFICATION_PROMPT,
    SUPPORT_VERIFICATION_PROMPT,
    SYSTEM_PROMPT,
    build_clarification_prompt,
    build_user_prompt,
    build_verification_prompt,
)
from app.retrieval.base import ScoredChunk

logger = logging.getLogger(__name__)


class LLMError(RuntimeError):
    """Raised when the configured language model cannot return an answer."""


@dataclass(frozen=True)
class AnswerSupport:
    supported: bool
    support_score: float


@dataclass(frozen=True)
class ClarificationAssessment:
    needs_clarification: bool
    clarification_question: str | None
    resolved_question: str | None


async def clarify_student_question(
    transcript: str,
    *,
    chunks: tuple[ScoredChunk, ...] = (),
    allow_follow_up: bool = True,
    client_factory: Callable[..., httpx.AsyncClient] = httpx.AsyncClient,
) -> ClarificationAssessment:
    """Decide whether the student needs to provide an essential missing detail."""
    provider = settings.llm_provider.strip().casefold()
    raw = await _complete(
        provider,
        CLARIFICATION_PROMPT if allow_follow_up else RESOLVE_CLARIFICATION_PROMPT,
        build_clarification_prompt(transcript, chunks),
        client_factory=client_factory,
    )
    try:
        result = json.loads(raw)
        needs_clarification = result["needs_clarification"]
        follow_up = result["clarification_question"]
        resolved_question = result["resolved_question"]
        if not isinstance(needs_clarification, bool):
            raise TypeError("invalid clarification decision")
        if needs_clarification:
            if not allow_follow_up:
                if isinstance(resolved_question, str) and resolved_question.strip():
                    return ClarificationAssessment(False, None, resolved_question.strip())
                return ClarificationAssessment(
                    False,
                    None,
                    _best_effort_resolved_question(transcript),
                )
            if not isinstance(follow_up, str) or not follow_up.strip():
                raise ValueError("missing clarification question")
            if resolved_question is not None:
                raise ValueError("resolved question must be null while clarifying")
            return ClarificationAssessment(True, follow_up.strip(), None)
        if not isinstance(resolved_question, str) or not resolved_question.strip():
            raise ValueError("missing resolved question")
        if follow_up is not None:
            raise ValueError("clarification question must be null when request is clear")
        return ClarificationAssessment(False, None, resolved_question.strip())
    except (KeyError, TypeError, ValueError) as exc:
        logger.warning("LLM provider %s returned an invalid clarification assessment", provider)
        raise LLMError("The language model returned an invalid clarification assessment") from exc


def _best_effort_resolved_question(transcript: str) -> str:
    student_messages = [
        line.removeprefix("Student: ").strip()
        for line in transcript.splitlines()
        if line.startswith("Student: ") and line.removeprefix("Student: ").strip()
    ]
    if len(student_messages) < 2:
        return student_messages[0] if student_messages else transcript.strip()
    return f"{student_messages[0]} Additional detail: {student_messages[-1]}"


async def generate_answer(
    question: str,
    chunks: tuple[ScoredChunk, ...],
    *,
    client_factory: Callable[..., httpx.AsyncClient] = httpx.AsyncClient,
) -> str:
    provider = settings.llm_provider.strip().casefold()
    return await _complete(
        provider,
        SYSTEM_PROMPT,
        build_user_prompt(question, chunks),
        client_factory=client_factory,
    )


async def verify_answer_support(
    question: str,
    answer: str,
    chunks: tuple[ScoredChunk, ...],
    *,
    client_factory: Callable[..., httpx.AsyncClient] = httpx.AsyncClient,
) -> AnswerSupport:
    """Independently check answer completeness and claim support against sources."""
    provider = settings.llm_provider.strip().casefold()
    raw = await _complete(
        provider,
        SUPPORT_VERIFICATION_PROMPT,
        build_verification_prompt(question, answer, chunks),
        client_factory=client_factory,
    )
    try:
        result = json.loads(raw)
        fully_answered = result["fully_answered"]
        support_score = result["support_score"]
        claims = result["claims"]
        if (
            not isinstance(fully_answered, bool)
            or isinstance(support_score, bool)
            or not isinstance(support_score, (float, int))
            or not 0 <= support_score <= 1
            or not isinstance(claims, list)
            or not claims
        ):
            raise ValueError("invalid verification fields")

        valid_source_ids = {f"S{index}" for index in range(1, len(chunks) + 1)}
        answer_source_ids = set(re.findall(r"\[(S\d+)\]", answer))
        claims_supported = all(
            isinstance(claim, dict)
            and claim.get("supported") is True
            and isinstance(claim.get("text"), str)
            and bool(claim["text"].strip())
            and isinstance(claim.get("source_ids"), list)
            and bool(claim["source_ids"])
            and set(claim["source_ids"]).issubset(valid_source_ids)
            and set(claim["source_ids"]).issubset(answer_source_ids)
            for claim in claims
        )
        cited_ids_valid = answer_source_ids.issubset(valid_source_ids)
        supported = fully_answered and claims_supported and cited_ids_valid
        return AnswerSupport(
            supported=supported,
            support_score=float(support_score) if supported else 0.0,
        )
    except (KeyError, TypeError, ValueError):
        logger.warning("LLM provider %s returned an invalid support assessment", provider)
        return AnswerSupport(supported=False, support_score=0.0)


async def _complete(
    provider: str,
    system_prompt: str,
    user_prompt: str,
    *,
    client_factory: Callable[..., httpx.AsyncClient],
) -> str:
    if not settings.llm_api_key:
        raise LLMError("LLM_API_KEY is not configured")

    headers, payload, url = _request_for_prompts(provider, system_prompt, user_prompt)
    if provider == "anthropic":
        headers["x-api-key"] = settings.llm_api_key
    else:
        headers["Authorization"] = f"Bearer {settings.llm_api_key}"

    try:
        async with client_factory(timeout=45.0) as client:
            response = await client.post(url, headers=headers, json=payload)
        response.raise_for_status()
        body = response.json()
        content = _extract_content(provider, body)
    except httpx.HTTPStatusError as exc:
        status_code = exc.response.status_code
        logger.warning("LLM provider %s returned HTTP %s", provider, status_code)
        if status_code in (401, 403):
            message = f"{_provider_label(provider)} rejected the API credentials (HTTP {status_code})"
        elif status_code == 404:
            message = f"{_provider_label(provider)} could not find the configured model (HTTP 404)"
        elif status_code == 429:
            message = f"{_provider_label(provider)} rate limit or quota was reached (HTTP 429)"
        else:
            message = f"{_provider_label(provider)} returned HTTP {status_code}"
        raise LLMError(message) from exc
    except httpx.RequestError as exc:
        logger.warning("Could not connect to LLM provider %s (%s)", provider, type(exc).__name__)
        raise LLMError(
            f"Could not connect to {_provider_label(provider)}. Check network or proxy settings."
        ) from exc
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        logger.warning("LLM provider %s returned an unreadable response", provider)
        raise LLMError(f"{_provider_label(provider)} returned an invalid response") from exc

    if not isinstance(content, str) or not content.strip():
        raise LLMError("The language model returned an empty answer")
    return content.strip()


def _request_for_prompts(
    provider: str,
    system_prompt: str,
    user_prompt: str,
) -> tuple[dict[str, str], dict, str]:
    if provider == "openai":
        model = settings.llm_model
        request_body = {
            "model": model,
            "temperature": 0,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        if model == "gpt-6-luna":
            request_body["reasoning_effort"] = "none"
        return (
            {"Content-Type": "application/json"},
            request_body,
            "https://api.openai.com/v1/chat/completions",
        )
    if provider == "anthropic":
        return (
            {"Content-Type": "application/json", "anthropic-version": "2023-06-01"},
            {
                "model": settings.llm_model,
                "max_tokens": 700,
                "temperature": 0,
                "system": system_prompt,
                "messages": [{"role": "user", "content": user_prompt}],
            },
            "https://api.anthropic.com/v1/messages",
        )
    raise LLMError("LLM_PROVIDER must be 'openai' or 'anthropic'")


def _extract_content(provider: str, body: dict) -> str:
    if provider == "openai":
        return body["choices"][0]["message"]["content"]
    return "\n".join(
        item["text"] for item in body["content"] if item.get("type") == "text"
    )


def _provider_label(provider: str) -> str:
    return {"openai": "OpenAI", "anthropic": "Anthropic"}.get(provider, "LLM provider")
