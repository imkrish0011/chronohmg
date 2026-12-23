"""Tests for normalization, deterministic IDs, binary vector packing, and secret redaction."""

import pytest

from chronohmg import MemoryOS, SecretDetectedError
from chronohmg.defaults import HashEmbedder
from chronohmg.encoding import (
    cosine_unit,
    l2_normalize,
    make_memory_id,
    normalize_proposition,
    normalize_scope,
    normalize_slot_key,
    pack_vector,
    unpack_vector,
)
from chronohmg.redact import scan_and_redact


def test_normalization_and_ids():
    a = normalize_proposition("  **Use   FastAPI**\r\nwith\u2019  `types`  ")
    assert a == "Use FastAPI with' types"
    assert normalize_proposition("Log _structured_ JSON with request_id and user_id.") == (
        "Log structured JSON with request_id and user_id."
    )
    assert make_memory_id("Use FastAPI", "repo:Atlas", 1.0) == make_memory_id("use fastapi", "repo:atlas", 1.0)
    assert normalize_scope("Repo:Atlas") == "repo:atlas"
    assert normalize_scope("") == "global"
    assert normalize_slot_key("Backend Framework!!") == "backend.framework"


def test_hash_embedder_determinism_and_blob_packing():
    emb = HashEmbedder(dim=128)
    v1 = emb.embed_doc("PostgreSQL 16 latency under 80ms")
    v2 = emb.embed_doc("PostgreSQL 16 latency under 80ms")
    v3 = emb.embed_doc("Cooking pasta with tomato sauce")
    assert v1 == v2
    assert cosine_unit(v1, v2) > 0.9999
    assert cosine_unit(v1, v3) < 0.4

    # float32 exactness
    blob_f32 = pack_vector(v1, "float32")
    assert len(blob_f32) == 2 + 128 * 4
    back_f32 = unpack_vector(blob_f32)
    assert max(abs(x - y) for x, y in zip(v1, back_f32, strict=True)) < 1e-6

    # int8 quantization compactness & low error
    blob_i8 = pack_vector(v1, "int8")
    assert len(blob_i8) == 2 + 4 + 128
    back_i8 = l2_normalize(unpack_vector(blob_i8))
    assert cosine_unit(v1, back_i8) > 0.995


@pytest.mark.parametrize(
    "fake_secret",
    [
        "sk-" + "A1b2C3d4E5f6G7h8I9j0K1l2",
        "sk-proj-" + "XyZ1234567890abcdefghijk",
        "sk-ant-" + "abcDEF1234567890GHIjklmn",
        "AIza" + "SyAbCdEfGhIjKlMnOpQrStUvWxYz0123456",
        "gsk_" + "AbCdEfGhIjKlMnOpQrStUvWxYz",
        "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8",
        "AKIA" + "IOSFODNN7EXAMPLE",
        "xoxb-" + "1234567890-abcdef123456",
        "hf_" + "AbCdEfGhIjKlMnOpQrStUvWxYz12345",
        "-----BEGIN RSA PRIVATE KEY-----\nabc",
        "-----BEGIN OPENSSH PRIVATE KEY-----\nabc",
    ],
)
def test_secret_scanner_blocks_keys(fake_secret):
    res = scan_and_redact(f"Remember my key is {fake_secret}")
    assert res.has_blocked
    assert fake_secret not in res.sanitized


def test_secret_scanner_masks_jwts_urls_passwords_and_allows_shas():
    jwt = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U"
    r1 = scan_and_redact(f"token is {jwt}")
    assert "jwt_token" in r1.masked_rules and jwt not in r1.sanitized

    r2 = scan_and_redact("connect postgres://admin:SuperPass99@db.local:5432/app")
    assert "url_credentials" in r2.masked_rules and "SuperPass99" not in r2.sanitized

    r3 = scan_and_redact("password=MySecretValue12345")
    assert "env_secret_assign" in r3.masked_rules and "MySecretValue12345" not in r3.sanitized

    # False-positive guards: git SHAs, UUIDs, normal paths MUST pass!
    clean = "Commit 9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08 for 550e8400-e29b-41d4-a716-446655440000 in /src/chronohmg/mos.py"
    r4 = scan_and_redact(clean)
    assert not r4.has_blocked and not r4.masked_rules


def test_memoryos_blocks_secret_and_never_logs_secret_value():
    fake = "sk-" + "ZzYyXx112233445566778899"
    with MemoryOS() as mem:
        with pytest.raises(SecretDetectedError):
            mem.ingest(f"Use key {fake}", turn_id="t_sec")
        assert mem.store.all_nodes(layer=0) == []
        events = mem.store.recent_events()
        assert any(e["kind"] == "REDACT" for e in events)
        assert all(fake not in e["summary"] for e in events)
