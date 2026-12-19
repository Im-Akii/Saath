"""Database access. Every transaction runs as the signed-in caregiver, so RLS applies."""

import json
from collections.abc import Iterator
from functools import lru_cache
from typing import Annotated, Any
from uuid import UUID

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


def act_as_caregiver(conn: Connection[DictRow], caregiver_id: UUID) -> None:
    """Drop the privileged login role, for the rest of the transaction."""
    claims: dict[str, Any] = {"sub": str(caregiver_id), "role": "authenticated"}
    conn.execute("select set_config('request.jwt.claims', %s, true)", (json.dumps(claims),))
    conn.execute("set local role authenticated")


def caregiver_connection(caregiver_id: CaregiverId) -> Iterator[Connection[DictRow]]:
    """One transaction per request, with the privileged login role dropped first."""
    with get_pool().connection() as conn:
        act_as_caregiver(conn, caregiver_id)
        yield conn


def agent_connection() -> Iterator[Connection[DictRow]]:
    """For the voice agent, which has no caregiver token.

    Starts privileged. Use it only to find whose request this is, then call act_as_caregiver.
    """
    with get_pool().connection() as conn:
        yield conn


# scope="function": commit before the response is sent, so a 201 means the row is stored.
Db = Annotated[Connection[DictRow], Depends(caregiver_connection, scope="function")]
AgentDb = Annotated[Connection[DictRow], Depends(agent_connection, scope="function")]
