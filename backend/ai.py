from functools import lru_cache
from typing import Annotated

from anthropic import Anthropic
from fastapi import Depends


@lru_cache
def get_ai_client() -> Anthropic:
    """One Claude client for the whole app, made the first time an endpoint needs it.

    Anthropic() with no arguments uses the `ant auth login` sign-in on this computer.
    Not made on import: the tests (and CI) have no sign-in.
    They replace this dependency with a fake instead, so no test ever calls the real API.
    """
    return Anthropic()


AiDep = Annotated[Anthropic, Depends(get_ai_client)]
