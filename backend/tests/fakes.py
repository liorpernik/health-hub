"""A scripted stand-in for the Anthropic client, shared by the assistant tests.

No test ever calls the real API, so the tests need no key and cost nothing.
"""

from types import SimpleNamespace


class FakeClaude:
    """Returns the scripted responses in order and records each request."""

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []
        self.messages = SimpleNamespace(create=self.create)

    def create(self, **kwargs):
        # Copy the list: the loop keeps appending to it after this call.
        self.calls.append({**kwargs, "messages": list(kwargs["messages"])})
        next_response = self.responses.pop(0)  # IndexError if the loop asks for more than the script has
        if isinstance(next_response, Exception):
            raise next_response  # e.g. Anthropic being down
        return next_response


def tool_use(name, tool_input, id="toolu_1"):
    return SimpleNamespace(type="tool_use", id=id, name=name, input=tool_input)


def text(words):
    return SimpleNamespace(type="text", text=words)


def response(stop_reason, *blocks):
    return SimpleNamespace(stop_reason=stop_reason, content=list(blocks))


def last_results(call):
    """The tool_result blocks the loop sent in this request (always the last message)."""
    return call["messages"][-1]["content"]
