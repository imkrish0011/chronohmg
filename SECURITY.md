# Security Policy

## Supported Versions

| Version | Supported |
|---------|-----------|
| `0.2.x` | Yes |
| `0.1.x` | Security fixes backported upon request (upgrade to `0.2.x` recommended) |

## Built-In Security Boundaries

`chronohmg` treats memory ingestion as an untrusted-input boundary:

1. **Pre-ingest secret & credential shield (`chronohmg.redact`):** Blocks 11 high-confidence secret formats (OpenAI, Anthropic, Google, Groq, GitHub PATs, AWS, Slack, Stripe live, HuggingFace, PEM private keys), masks JWTs / URL credentials / env-style secret assignments, and flags high-entropy mixed-case blobs (`> 4.5` bits/char) while allowlisting git commit SHAs and UUIDs. Redaction logs **rule names only**, never matched secret values.
2. **Anti-poisoning trust policy (`SourceTier.UNTRUSTED`):** Pasted external content (web pages, PDFs, emails) is quarantined at `C = 0.333` and structurally prevented from issuing `TEMPORAL_SHIFT` replacements against standing rules.
3. **Cross-scope isolation (`ScopedFork`):** Queries strictly filter to compatible scopes (`scope == query_scope` or `global`, or strictly `scope == query_scope` when `strict_scope=True`).
4. **Tamper-evident cold archive (`archive.jsonl`):** Every archived record chains a SHA-256 digest over the previous hash and canonical JSON payload; verify via `chronohmg verify-archive`.

> **Important:** `chronohmg` is an embedded local library, not a hardened multi-tenant network service. If exposing it over HTTP/MCP (e.g., via a daemon), bind to `127.0.0.1`, enforce authentication, and set `ChronoConfig.rate_limit_writes_per_min > 0`.

## Reporting a Vulnerability

Please do **not** open public issues with exploit details or real credentials. Report security concerns privately by emailing **ks9875277@gmail.com** with:
- Affected version and reproduction steps
- Potential impact (e.g., secret leak, scope bypass, archive tampering, XML/SQL injection)
- Suggested fix if available

We aim to acknowledge reports within 72 hours.
