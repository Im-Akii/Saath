"""Tests use a throwaway bundled Postgres and tokens signed by a throwaway key."""

import os
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

# Set before the app is imported, so a developer's real .env is never used.
SUPABASE_URL = "http://supabase.test"
TOOL_SECRET = "test-tool-secret"
os.environ["SUPABASE_URL"] = SUPABASE_URL
os.environ["DATABASE_URL"] = "set-by-the-database-fixture"
os.environ["SUPABASE_JWT_SECRET"] = ""
os.environ["BOLNA_API_KEY"] = "test-bolna-key"
os.environ["BOLNA_AGENT_ID"] = "test-agent"
os.environ["BOLNA_TOOL_SECRET"] = TOOL_SECRET
os.environ["TWILIO_ACCOUNT_SID"] = "test-sid"
os.environ["TWILIO_AUTH_TOKEN"] = "test-token"
os.environ["TWILIO_WHATSAPP_FROM"] = "whatsapp:+910000000091"
os.environ["CAREGIVER_WHATSAPP_TO"] = "+910000000092"

import httpx  # noqa: E402
import jwt  # noqa: E402
import pgserver  # noqa: E402
import psycopg  # noqa: E402
import pytest  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import ec  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import auth, bolna, tools  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.main import app  # noqa: E402

MIGRATIONS = Path(__file__).resolve().parents[2] / "supabase" / "migrations"
SIGNING_KEY = ec.generate_private_key(ec.SECP256R1())


def make_token(
    user_id: UUID | str, key: Any = SIGNING_KEY, alg: str = "ES256", **claims: Any
) -> str:
    payload = {
        "sub": str(user_id),
        "aud": "authenticated",
        "role": "authenticated",
        "iss": f"{SUPABASE_URL}/auth/v1",
        "exp": int(time.time()) + 300,
        **claims,
    }
    return jwt.encode(payload, key, algorithm=alg)


@pytest.fixture(autouse=True)
def signing_key(monkeypatch: pytest.MonkeyPatch) -> None:
    jwks = SimpleNamespace(
        get_signing_key_from_jwt=lambda _: SimpleNamespace(key=SIGNING_KEY.public_key())
    )
    monkeypatch.setattr(auth, "get_jwks_client", lambda: jwks)


class FakeBolna:
    """Records what would have gone to Bolna and Twilio. No test can reach the network."""

    def __init__(self) -> None:
        self.requests: list[tuple[str, Any]] = []
        self.fail = False
        self.messages: list[str] = []
        self.twilio_fails = False

    def post(self, url: str, *, timeout: float, **sent: Any) -> Any:
        if url.startswith("https://api.twilio.com/"):
            return self.twilio(url, **sent)
        return self.bolna(url, **sent)

    def twilio(self, url: str, *, data: dict[str, str], auth: tuple[str, str]) -> Any:
        assert url.endswith("/2010-04-01/Accounts/test-sid/Messages.json")
        assert auth == ("test-sid", "test-token")
        assert data["From"] == "whatsapp:+910000000091"
        assert data["To"] == "whatsapp:+910000000092"
        if self.twilio_fails:
            return httpx.Response(400, json={"code": 63015, "message": "has not joined"})
        self.messages.append(data["Body"])
        return httpx.Response(201, json={"status": "queued"})

    def bolna(self, url: str, *, json: Any, headers: dict[str, str]) -> Any:
        assert headers == {"Authorization": "Bearer test-bolna-key"}
        if self.fail:
            return httpx.Response(400, json={"message": "balance is too low"})
        self.requests.append((url.removeprefix("https://api.bolna.ai"), json))
        return httpx.Response(200, json={"status": "queued", "execution_id": str(uuid4())})

    @property
    def calls(self) -> list[Any]:
        return [body for path, body in self.requests if path == "/call"]

    @property
    def stops(self) -> list[str]:
        return [path for path, _ in self.requests if path.endswith("/stop")]


@pytest.fixture(autouse=True)
def phone(monkeypatch: pytest.MonkeyPatch) -> FakeBolna:
    fake = FakeBolna()
    monkeypatch.setattr(bolna.httpx, "post", fake.post)
    tools.failures.clear()
    return fake


@pytest.fixture(scope="session")
def admin_db(tmp_path_factory: pytest.TempPathFactory) -> Iterator[psycopg.Connection]:
    server = pgserver.get_server(tmp_path_factory.mktemp("pg") / "data", cleanup_mode="stop")
    get_settings().database_url = server.get_uri()
    with psycopg.connect(server.get_uri(), autocommit=True) as conn:
        conn.execute((Path(__file__).parent / "supabase_shim.sql").read_bytes())
        for migration in sorted(MIGRATIONS.glob("*.sql")):
            conn.execute(migration.read_bytes())
        yield conn
    server.cleanup()


@pytest.fixture(scope="session")
def api(admin_db: psycopg.Connection) -> Iterator[TestClient]:
    with TestClient(app) as client:
        yield client


@pytest.fixture
def new_caregiver(admin_db: psycopg.Connection) -> Iterator[Callable[[], UUID]]:
    created: list[UUID] = []

    def create() -> UUID:
        user_id = uuid4()
        admin_db.execute(
            "insert into auth.users (id, email) values (%s, %s)",
            (user_id, f"{user_id}@example.test"),
        )
        created.append(user_id)
        return user_id

    yield create
    for user_id in created:
        admin_db.execute("delete from auth.users where id = %s", (user_id,))


class Caregiver:
    """An API client signed in as one caregiver.

    Paths without a leading slash belong to the person added last, or chosen with `person_id`.
    """

    def __init__(self, api: TestClient, user_id: UUID) -> None:
        self.api, self.id = api, user_id
        self.person_id = ""
        self.headers = {"Authorization": f"Bearer {make_token(user_id)}"}

    def url(self, path: str) -> str:
        return path if path.startswith("/") else f"/api/recipients/{self.person_id}/{path}"

    def get(self, path: str) -> Any:
        return self.api.get(self.url(path), headers=self.headers)

    def send(self, method: str, path: str, body: dict[str, Any]) -> Any:
        return self.api.request(method, self.url(path), json=body, headers=self.headers)

    def with_recipient(self, **overrides: Any) -> "Caregiver":
        response = self.send("POST", "/api/recipients", {**RECIPIENT, **overrides})
        assert response.status_code == 201, response.text
        self.person_id = response.json()["id"]
        return self


RECIPIENT = {"name": "Kamala Example", "phone": "+91 00000 00001", "language": "hi"}


@pytest.fixture
def asha(api: TestClient, new_caregiver: Callable[[], UUID]) -> Caregiver:
    return Caregiver(api, new_caregiver())


@pytest.fixture
def ravi(api: TestClient, new_caregiver: Callable[[], UUID]) -> Caregiver:
    return Caregiver(api, new_caregiver())
