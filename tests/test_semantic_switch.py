"""The semantic constraint switch is opt-in, redacts, and reaches ingest."""

from chronohmg import constraints
from chronohmg.defaults import RuleExtractor


class _FakeClient:
    def __init__(self) -> None:
        self.seen: list[str] = []

    def chat_json(self, system: str, user: str, temperature: float = 0.0) -> dict[str, object]:
        self.seen.append(user)
        return {"is_constraint": True, "confidence": 0.9}


def test_switch_is_off_by_default(monkeypatch) -> None:
    monkeypatch.delenv("CHRONOHMG_SEMANTIC_CONSTRAINTS", raising=False)
    assert constraints.semantic_client_from_env() is None


def test_budget_redacts_before_sending() -> None:
    fake = _FakeClient()
    constraints._BudgetedClient(fake).chat_json("s", "My password is Abc123!x")
    assert "Abc123" not in fake.seen[0]


def test_env_switch_reaches_ingest(monkeypatch) -> None:
    fake = _FakeClient()
    monkeypatch.setattr("chronohmg.defaults.semantic_client_from_env", lambda: fake)
    RuleExtractor()._extract_one("Please refrain from upgrading React.", "repo:x")
    assert fake.seen
