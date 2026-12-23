"""Decode model decisions without inferring intent from user phrasing."""

import json

from pydantic import TypeAdapter

from omnix_cli.agents.master.models import Decision, Reply
from omnix_cli.providers.exceptions import ProviderRequestError

_decision: TypeAdapter[Decision] = TypeAdapter(Decision)


def _unique_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("Duplicate field")
    return fields


def parse_decision(response: str) -> Decision:
    """Only a complete, unambiguous tool response can authorize an action."""
    text = response.strip()
    if not text:
        raise ProviderRequestError("Master provider returned an empty response.")
    header, _, body = text.partition("\n")
    if header.strip().lower() in {"```json", "```"} and body.endswith("\n```"):
        text = body[:-4].strip()
    elif not text.startswith(("{", "[", "```json")):
        # Providers that ignore the JSON contract can still answer in plain text.
        return Reply(action="reply", text=text)
    try:
        try:
            data = json.loads(text, object_pairs_hook=_unique_fields)
        except json.JSONDecodeError:
            # Some models leave literal line breaks inside conversational answers.
            data = json.loads(text, strict=False, object_pairs_hook=_unique_fields)
            if not isinstance(data, dict) or set(data) != {"action", "text"}:
                raise
            return Reply.model_validate(data)
        return _decision.validate_python(data)
    except ValueError as exc:
        raise ProviderRequestError(
            "Master returned an invalid decision. No action was taken. Please try again."
        ) from exc
