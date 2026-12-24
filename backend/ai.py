from functools import lru_cache
from typing import Annotated

from anthropic import Anthropic
from fastapi import Depends


@lru_cache
def get_ai_client() -> Anthropic:
    """One Claude client for the whole app, made the first time an endpoint needs it.

    Not made on import, because tests and CI have no key: they replace this dependency
    with a fake, so no test ever calls the real API.
    """
    return Anthropic()


AiDep = Annotated[Anthropic, Depends(get_ai_client)]
