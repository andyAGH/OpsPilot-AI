"""Opt-in OpenAI Responses API adapter for one bounded graph run."""
import json
import os
import httpx
from openai import OpenAI, OpenAIError

MODEL = "gpt-6.1-terra"


class ProviderError(ValueError):
    pass


def schema_for(kind, payload):
    def choice(values):
        return {"type": "string", "enum": list(values)}

    if kind == "tool":
        fields = {"tool": choice(payload["tools"])}
    elif kind == "case_id":
        fields = {"case_id": choice(row["id"] for row in payload["history"])}
    elif kind == "diagnosis":
        fields = {
            "diagnosis": choice(["slow SQL", "pool exhaustion", "CPU saturation", "inconclusive"]),
            "citations": {"type": "array", "items": choice(payload),
                          "minItems": 2, "maxItems": 2},
            "next_check": choice(["transaction and SQL durations", "CPU usage",
                                  "connection hold times", "request rate"]),
        }
    else:
        raise ProviderError("Unsupported response type")
    return {"type": "object", "properties": fields, "required": list(fields),
            "additionalProperties": False}


class CloudRun:
    def __init__(self):
        if not os.getenv("OPENAI_API_KEY", "").strip():
            raise ProviderError("Set OPENAI_API_KEY in your environment")
        self.calls = self.input_tokens = self.output_tokens = 0

    def complete(self, instructions, payload, kind, timeout):
        content = json.dumps(payload, allow_nan=False)
        if self.calls >= 4 or timeout <= 0 or len(content) + len(instructions) > 5000:
            raise ProviderError("Request budget exceeded")
        schema = schema_for(kind, payload)
        self.calls += 1
        try:
            # Do not follow custom proxy/base URL settings or retry billable calls.
            with OpenAI(base_url="https://api.openai.com/v1", max_retries=0,
                        http_client=httpx.Client(trust_env=False, follow_redirects=False),
                        timeout=min(timeout, 25)) as client:
                response = client.responses.create(
                    model=MODEL, instructions=instructions, input=content,
                    store=False, reasoning={"effort": "none"}, max_output_tokens=160,
                    text={"format": {"type": "json_schema", "strict": True,
                                     "name": kind, "schema": schema}})
        except OpenAIError as exc:
            code = getattr(exc, "status_code", None)
            raise ProviderError(f"OpenAI request failed ({code or type(exc).__name__})") from None
        if response.usage:
            self.input_tokens += response.usage.input_tokens
            self.output_tokens += response.usage.output_tokens
        if response.status != "completed" or not response.output_text:
            raise ProviderError("Incomplete response or refusal")
        try:
            result = json.loads(response.output_text)
        except ValueError:
            raise ProviderError("Invalid JSON") from None
        if not isinstance(result, dict) or result.keys() != schema["properties"].keys():
            raise ProviderError("Invalid response shape")
        for key, spec in schema["properties"].items():
            val = result[key]
            if key == "citations":
                if not isinstance(val, list) or len(val) != 2 or any(v not in payload for v in val):
                    raise ProviderError("Invalid citations")
            elif val not in spec["enum"]:
                raise ProviderError("Invalid choice")
        return result
