"""Database access. Every transaction runs as the signed-in caregiver, so RLS applies."""

import json
from collections.abc import Iterator
from functools import lru_cache
from typing import Annotated, Any

from fastapi import Depends
from psycopg import Connection
from psycopg.rows import DictRow, dict_row
from psycopg_pool import ConnectionPool

from .auth import CaregiverId
from .config import get_settings


@lru_cache
def get_pool() -> ConnectionPool[Connection[DictRow]]:
    # prepare_threshold=None keeps this compatible with Supabase's transaction pooler.
    return ConnectionPool(
        get_settings().database_url,
        connection_class=Connection[DictRow],
        kwargs={"row_factory": dict_row, "prepare_threshold": None},
        min_size=1,
        max_size=5,
        timeout=10,
        open=False,
    )


def caregiver_connection(caregiver_id: CaregiverId) -> Iterator[Connection[DictRow]]:
    """One transaction per request, with the privileged login role dropped first."""
    claims: dict[str, Any] = {"sub": str(caregiver_id), "role": "authenticated"}
    with get_pool().connection() as conn:
        conn.execute("select set_config('request.jwt.claims', %s, true)", (json.dumps(claims),))
        conn.execute("set local role authenticated")
        yield conn


# scope="function": commit before the response is sent, so a 201 means the row is stored.
Db = Annotated[Connection[DictRow], Depends(caregiver_connection, scope="function")]
