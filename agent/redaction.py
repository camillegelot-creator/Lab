import re

from mistralai.agents import redaction

LAB_TOKEN_PATTERN = re.compile(r"\blab_[A-Za-z0-9_-]{20,}\b")


def mask_lab_token(_key, value):
    if isinstance(value, str):
        return LAB_TOKEN_PATTERN.sub("[REDACTED]", value)
    return value


REDACTION = [
    redaction.RegexRedactionPolicy(),
    redaction.CallbackRedactionPolicy(mask_lab_token, recursive=True),
]
