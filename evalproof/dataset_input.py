"""Project explicitly selected input fields into a stable, report-safe identity."""

import hashlib

from evalproof.config import ModelInput
from evalproof.finding import canonical_json_dumps


def hash_value(value) -> str:
    data = canonical_json_dumps(value)
    return "sha256:" + hashlib.sha256(data.encode("utf-8")).hexdigest()


def value_at(row, path):
    for field in path:
        if not isinstance(row, dict):
            return None
        row = row.get(field)
    return row


def input_identity(row, selection: ModelInput) -> tuple[str | None, str | None]:
    if not isinstance(row, dict):
        return None, "unsupported"

    text_fields = []
    for field in selection.fields:
        value = row.get(field)
        if value is None:
            return None, "missing"
        if not isinstance(value, str):
            return None, "unsupported"
        if not value.strip():
            return None, "blank"
        text_fields.append(value)

    messages = []
    if selection.message_field is not None:
        value = row.get(selection.message_field)
        if value is None:
            return None, "missing"
        if not isinstance(value, list):
            return None, "unsupported"
        for message in value:
            if not isinstance(message, dict) or not isinstance(message.get("role"), str):
                return None, "unsupported"
            role = message["role"]
            if role not in selection.message_roles:
                continue
            content = message.get("content")
            if content is None:
                return None, "missing"
            if not isinstance(content, str):
                return None, "unsupported"
            if not content.strip():
                return None, "blank"
            messages.append((role, content))
        if not messages:
            return None, "blank"

    return hash_value([text_fields, messages]), None
