from functools import lru_cache
from typing import Annotated

from anthropic import Anthropic
from fastapi import Depends


@lru_cache
def get_ai_client() -> Anthropic:
    """One Claude client for the whole app, made the first time an endpoint needs it.

    Not made on import: Anthropic() needs ANTHROPIC_API_KEY, and the tests (and CI) have none.
    They replace this dependency with a fake instead, so no test ever calls the real API.
    """
    return Anthropic()


AiDep = Annotated[Anthropic, Depends(get_ai_client)]
