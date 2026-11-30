import pytest
from typing import Dict, Generator, Optional
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, Session
from sqlalchemy.pool import StaticPool
from fastapi.testclient import TestClient

from app.database.base import Base
from app.database.connection import get_db
from app.main import app
from app.routes.auth import create_access_token
from app.services.ml_service import MLService, ml_service

# Isolated SQLite in-memory database for testing
TEST_DATABASE_URL = "sqlite:///:memory:"

test_engine = create_engine(
    TEST_DATABASE_URL,
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)


def make_auth_headers(
    role: str = "Administrator",
    sub: str = "9001",
    email: Optional[str] = None,
    name: Optional[str] = None,
    credential_id: Optional[str] = None,
    ambulance_id: Optional[int] = None,
    hospital_id: Optional[int] = None,
) -> Dict[str, str]:
    """Build Authorization Bearer headers for a given role and optional resource scope."""
    safe_slug = role.lower().replace(" ", ".")
    payload = {
        "sub": str(sub),
        "email": email or f"{safe_slug}@test.sern.local",
        "role": role,
        "name": name or f"Test {role}",
    }
    if credential_id is not None:
        payload["credential_id"] = credential_id
    if ambulance_id is not None:
        payload["ambulance_id"] = ambulance_id
    if hospital_id is not None:
        payload["hospital_id"] = hospital_id
    token = create_access_token(payload)
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(scope="function")
def db_session() -> Generator[Session, None, None]:
    """Provides a fresh database session for each test function."""
    Base.metadata.create_all(bind=test_engine)
    session = TestingSessionLocal()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=test_engine)


@pytest.fixture(scope="function")
def client(db_session: Session) -> Generator[TestClient, None, None]:
    """Unauthenticated TestClient bound to an isolated in-memory DB."""
    def override_get_db():
        try:
            yield db_session
        finally:
            pass

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture(scope="function")
def admin_headers() -> Dict[str, str]:
    return make_auth_headers(role="Administrator", sub="9001", credential_id="ADMIN-HQ-2026")


@pytest.fixture(scope="function")
def citizen_headers() -> Dict[str, str]:
    return make_auth_headers(role="Public Citizen", sub="9101")


@pytest.fixture(scope="function")
def ambulance_headers() -> Dict[str, str]:
    return make_auth_headers(role="Ambulance Staff", sub="9201", credential_id="KA-01-EM-1080")


@pytest.fixture(scope="function")
def hospital_headers() -> Dict[str, str]:
    return make_auth_headers(role="Hospital Staff", sub="9301", credential_id="HOSP-BLR-01")


@pytest.fixture(scope="function")
def admin_client(db_session: Session, admin_headers: Dict[str, str]) -> Generator[TestClient, None, None]:
    """TestClient pre-configured with Administrator Bearer authorization."""
    def override_get_db():
        try:
            yield db_session
        finally:
            pass

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app, headers=admin_headers) as test_client:
        yield test_client
    app.dependency_overrides.clear()


class MockPredictor:
    """Mock predictor for controlled test scenarios without loading full model file."""
    def __init__(self, detected: bool = True, probability: float = 0.85, threshold: float = 0.3356):
        self.detected = detected
        self.probability = probability
        self.threshold = threshold

    def predict(self, sensor_data):
        return {
            "accident_detected": self.detected,
            "accident_probability": self.probability,
            "threshold": self.threshold
        }


@pytest.fixture
def mock_ml_service():
    """Provides an MLService backed by a mock positive predictor."""
    return MLService(predictor_instance=MockPredictor(detected=True, probability=0.88))


@pytest.fixture
def mock_ml_service_negative():
    """Provides an MLService backed by a mock negative predictor."""
    return MLService(predictor_instance=MockPredictor(detected=False, probability=0.08))
