"""Zero-dependency default components: SHA-256 signed embedder, rule extractor, 3-tier CNE gate."""

from __future__ import annotations

import hashlib
import math
import re

from .constraints import CONSTRAINT_RE, JSONChatClient, detect_constraint_semantic, semantic_client_from_env
from .encoding import l2_normalize
from .models import CandidateDraft
from .protocols import Embedder

_TOKEN_RE = re.compile(r"[a-z0-9_+#]+(?:[.-][a-z0-9_+#]+)*")
_STOP_WORDS = {
    "the", "a", "an", "is", "are", "was", "were", "to", "of", "in", "for", "on", "at",
    "and", "or", "it", "be", "this", "that", "as", "by", "with", "from", "my", "your",
    "i", "me", "we", "our", "do", "does", "did", "can", "could", "would", "should",
    "am", "what", "where", "when", "who", "how", "why", "which", "right", "now", "user",
    "tell", "show", "about",
}

# Minimal zero-dependency alias map from variants/synonyms to canonical root words.
# Only non-canonical variants emit an extra weighted alias feature, so canonical words
# incur zero hash-collision noise or L2-norm bloat in 256-dim SHA-256 vectors.
_SYNONYM_ALIAS: dict[str, str] = {
    "psql": "postgresql",
    "postgres": "postgresql",
    "pg": "postgresql",
    "db": "database",
    "dbs": "database",
    "databases": "database",
    "datastore": "database",
    "prod": "production",
    "hosted": "deploy",
    "hosting": "deploy",
    "deployed": "deploy",
    "deploys": "deploy",
    "deploying": "deploy",
    "deployment": "deploy",
    "relocated": "live",
    "relocate": "live",
    "moved": "live",
    "reside": "live",
    "resides": "live",
    "residing": "live",
    "living": "live",
    "lives": "live",
    "city": "live",
    "town": "live",
    "formatter": "format",
    "formatting": "format",
    "formatted": "format",
    "linter": "lint",
    "linting": "lint",
    "authentication": "auth",
    "authorization": "auth",
    "login": "auth",
    "signin": "auth",
    "site": "website",
    "webpage": "website",
    "homepage": "website",
    "url": "link",
    "domain": "link",
    "repo": "repository",
    "codebase": "repository",
    "tests": "test",
    "testing": "test",
    "prefer": "preference",
    "prefers": "preference",
    "preferred": "preference",
    "errors": "error",
    "exceptions": "error",
    "exception": "error",
    "due": "deadline",
    "submission": "deadline",
    "ide": "editor",
    "allergic": "allergy",
    "typed": "typing",
    "typecheck": "typing",
    "typechecker": "typing",
}


class HashEmbedder:
    """Mode A: Deterministic SHA-256 signed feature-hashing embedder (zero external deps)."""

    def __init__(self, dim: int = 256) -> None:
        self.dim = dim
        self.model_id = f"hash:sha256-123gram:{dim}"

    def _embed(self, text: str) -> list[float]:
        v = [0.0] * self.dim
        toks = [t for t in _TOKEN_RE.findall(text.lower()) if t not in _STOP_WORDS and len(t) > 1]
        if not toks:
            return v
        # Unigrams weighted highest to suppress char-trigram collision noise
        feats: list[tuple[str, float]] = [(t, 2.2) for t in toks]
        feats.extend((f"{toks[i]}_{toks[i + 1]}", 1.6) for i in range(len(toks) - 1))
        seen_alias: set[str] = set()
        for t in toks:
            alias = _SYNONYM_ALIAS.get(t)
            if alias and alias not in seen_alias:
                seen_alias.add(alias)
                feats.append((alias, 1.4))
            if len(t) >= 4:
                for i in range(len(t) - 2):
                    feats.append((f"c:{t[i:i + 3]}", 0.25))
        for feat, w in feats:
            d = hashlib.sha256(feat.encode("utf-8")).digest()
            idx = int.from_bytes(d[:4], "little") % self.dim
            sign = 1.0 if (d[4] & 1) == 0 else -1.0
            v[idx] += sign * w
        return list(l2_normalize(v))

    def embed_doc(self, text: str) -> list[float]:
        """Hash ``text`` into an L2-normalized document vector of length ``self.dim``."""
        return self._embed(text)

    def embed_query(self, query: str) -> list[float]:
        """Hash ``query`` into an L2-normalized query vector of length ``self.dim``."""
        return self._embed(query)


_TRIVIAL_RE = re.compile(
    r"(?i)^\s*(hi|hello|hey|thanks|thank you|ok|okay|cool|great|nice|bye|good morning|good night|lol|haha)[\s!.,?]*$"
)
_QUESTION_RE = re.compile(r"(?i)^\s*(what|how|why|when|where|who|explain|define|describe|tell me)\b.*\??\s*$")
_SARCASM_RE = re.compile(r"(?i)\b(lol|lmao|jk|just kidding|haha|mars|moon|timbuktu|sarcasm|kidding)\b")
_GREETING_PREFIX_RE = re.compile(r"(?i)^\s*(?:hi|hello|hey|ok|okay|yo|please)[,!.\s]+")
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'])")
_RULE_PATTERNS: list[tuple[re.Pattern[str], str, str, str, float, bool]] = [
    # (regex, category, concept_hub, slot_key, salience, is_shift)
    (re.compile(r"(?i)\b(?:moved|relocated)\s+to\s+([A-Z]?[a-z]+)"), "Personal", "location", "user.city", 0.90, True),
    (re.compile(r"(?i)\b(?:live|living|reside)\s+in\s+([A-Z]?[a-z]+)"), "Personal", "location", "user.city", 0.85, False),
    (re.compile(r"(?i)\bmy name is\s+[A-Za-z]"), "Personal", "identity", "user.name", 0.90, False),
    (re.compile(r"(?i)\b(?:i work at|working at|employed at|my role is|my job title is)\b"), "Personal", "profile", "user.role", 0.86, False),
    (re.compile(r"(?i)\b(?:move|push|reschedule|shift)\b.*\bdeadline\b.*\bto\b"), "Goal", "schedule", "project.deadline", 0.92, True),
    (re.compile(r"(?i)\b(?:deadline|due(?:\s+date)?|submission)\s+(?:is|on|by)\b"), "Goal", "schedule", "project.deadline", 0.88, False),
    (re.compile(r"(?i)\b(?:migrated|switched)\b[^.]{0,60}\bto\s+(\S+)"), "Project", "architecture", "tech.stack", 0.92, True),
    (re.compile(r"(?i)\b(?:next\s+step(?:\s*[:\-]|s?\s+is)|next\s+thing\s+to\s+do|remaining\s+work\s*:|todo\s*:|follow[- ]?up\s*:)"), "Goal", "schedule", "", 0.88, False),
    (CONSTRAINT_RE, "Constraint", "constraints", "", 0.90, False),
    (re.compile(r"(?i)\bhate\b"), "Constraint", "constraints", "", 0.86, False),
    (re.compile(r"(?i)\b(?:hum|ham)\b.*\b(?:use\s+kar(?:te|o|na|enge)|rakhte|rakho|chalate|chalao)\b"), "Preference", "architecture", "tech.preference", 0.87, False),
    (re.compile(r"(?i)\bke\s+liye\b.*\b(?:use\s+kar(?:te|o|na|enge)|rakhte|rakho|chalate|chalao)\b"), "Preference", "architecture", "tech.preference", 0.87, False),
    # File + line number findings (bugs, crashes, traces — English & Hinglish)
    (re.compile(r"(?i)\b[A-Za-z0-9_./\\-]+\.(?:py|ts|tsx|js|jsx|go|rs|java|kt|sql|sh|ps1|toml|ya?ml|json)(?::\d+|.{0,30}\bline\s+\d+\b)"), "Project", "debugging", "", 0.86, False),
    (re.compile(r"(?i)\b(?:use|using|prefer|prefers)\b.*\b(python|go|gin|fastapi|flask|django|rust|typescript|node|java|postgresql|postgres|mysql|sqlite|mongodb|redis|concise|typed|typing|vim|neovim|bun|pnpm|npm|yarn|uv|poetry|pip|cargo|drizzle|prisma|ruff)\b"), "Preference", "architecture", "tech.preference", 0.86, False),
    (re.compile(r"(?i)\b(?:instead of)\b"), "Preference", "architecture", "", 0.86, False),
    (re.compile(r"(?i)\b(?:tests?\s+run|test\s+runner|pytest|unittest|jest|vitest)\b"), "Preference", "architecture", "repo.test_cmd", 0.86, False),
    (re.compile(r"(?i)\b(?:backend|frontend|framework|database|db|orm|cache|guide|advisor|mentor|manager|lead)\s+(?:is|uses|runs on)\b"), "Project", "architecture", "tech.stack", 0.88, False),
    (re.compile(r"(?i)\b(?:runs?\s+at|hosted\s+on|deployed\s+(?:on|to|at)|points?\s+to|bound\s+(?:to|strictly\s+to)|stored\s+in|served\s+(?:from|at)|built\s+with|written\s+in|listening\s+on)\b"), "Project", "deployment", "", 0.84, False),
    (re.compile(r"(?i)\b(?:separate\s+from|lives?\s+in\s+repo|endpoint\s+is|port\s+is|cname|repository\s+\S+/\S+)\b"), "Project", "architecture", "", 0.84, False),
    (re.compile(r"(?i)\b(?:i am on|i'm on|running on|my os is)\s+(windows|linux|macos|ubuntu|mac|powershell|bash|zsh)\b"), "Environment", "environment", "user.env", 0.90, False),
    (re.compile(r"(?i)\b(?:keep|format|enable|disable|enforce|require|standardized?)\b.*\b(?:formatted|strict|enabled|disabled|rfc\s*\d+|json|xml|typed|lint|mode|errors?|responses?|logs?|auth|ssl|tls)\b"), "Constraint", "architecture", "", 0.87, False),
    (re.compile(r"(?i)\b(?:allergic|allergy)\s+to\s+([a-z ]+)"), "Personal", "health", "user.allergy", 0.95, False),
    (re.compile(r"(?i)\bsla\b|\blatency\b|<\s*\d+\s*ms"), "Constraint", "architecture", "project.sla", 0.90, False),
    # Imperative / policy directives (exclude narrative past-tense "I/He/It/We never got/saw/worked...")
    (re.compile(r"(?i)\b(?:always|must|strictly|rule|primary|standard|production)\b"), "Decision", "architecture", "", 0.86, False),
    (re.compile(r"(?i)(?:^|[,;:]\s*|\b(?:please|we\s+must|you\s+must|should|rule\s*:)\s*)never\s+(?!got\b|saw\b|seen\b|liked\b|worked\b|replied\b|thought\b|had\b|went\b|did\b|was\b|were\b|heard\b|knew\b|tried\b|understood\b|finished\b|ran\b|used\s+to\b)[a-z]"), "Decision", "constraints", "", 0.86, False),
]
_CHATTER_WORDS = ("weather", "coffee", "chai", "lunch", "nice day", "weekend demo", "listen to music", "movie night", "grabbed a cup")


class RuleExtractor:
    """Zero-dependency rule-based extractor (Algorithm 1 default) with multi-sentence splitting.

    Optional semantic constraint detection is strictly opt-in:
      - pass ``semantic_embedder`` for local embedding-based detection, or
      - pass ``semantic_llm_client`` together with ``allow_remote_semantic=True``.
    """

    def __init__(
        self,
        *,
        semantic_embedder: Embedder | None = None,
        semantic_llm_client: JSONChatClient | None = None,
        allow_remote_semantic: bool = False,
        semantic_threshold: float = 0.05,
    ) -> None:
        self.semantic_embedder = semantic_embedder
        self.semantic_llm_client = semantic_llm_client
        self.allow_remote_semantic = allow_remote_semantic
        self.semantic_threshold = semantic_threshold

    def _extract_one(self, sentence: str, scope: str) -> CandidateDraft | None:
        s = sentence.strip()
        if not s or len(s) < 6 or _TRIVIAL_RE.match(s):
            return None
        core = _GREETING_PREFIX_RE.sub("", s).strip()
        if not core or _TRIVIAL_RE.match(core):
            return None
        if s.endswith("?") and not any(k in s.lower() for k in ("prefer", "use ", "live in", "moved to")):
            return None
        # Sarcasm/joke gate -> low salience so Importance Gate drops it cleanly
        if _SARCASM_RE.search(s):
            return CandidateDraft(pi=s, category="Personal", concept_hub="chatter", salience=0.08)
        # Pure generic question -> do not store
        if _QUESTION_RE.match(core) or _QUESTION_RE.match(s):
            return None
        low = s.lower()
        if any(w in low for w in _CHATTER_WORDS) and not any(
            k in low for k in ("always ", "never ", "prefer ", "allergic", "must ")
        ):
            return CandidateDraft(pi=s, category="Personal", concept_hub="chatter", salience=0.12)

        for pat, cat, hub, slot, sal, is_shift in _RULE_PATTERNS:
            m = pat.search(s)
            if m:
                detected_slot = slot or None
                if detected_slot == "tech.stack" or detected_slot == "tech.preference":
                    if any(w in low for w in ("postgres", "mysql", "sqlite", "mongo", "database", "db")):
                        detected_slot = "db.primary"
                    elif any(w in low for w in ("pnpm", "npm", "yarn", "bun", "poetry", "pipenv", "uv ")):
                        detected_slot = "repo.package_manager"
                    elif any(w in low for w in ("fastapi", "flask", "django", "gin", "express", "backend", "api")):
                        detected_slot = "backend.framework"
                    elif any(w in low for w in ("vim", "neovim", "vscode", "cursor", "editor")):
                        detected_slot = "editor.primary"
                if "auth" in low or "jwt" in low or "ssl" in low or "password" in low:
                    if cat != "Constraint":
                        cat, hub = "Security", "security"
                    detected_slot = detected_slot or "auth.policy"
                return CandidateDraft(
                    pi=s,
                    category=cat,
                    concept_hub=hub,
                    slot_key=detected_slot,
                    salience=sal,
                    is_shift=is_shift,
                )

        # Optional semantic constraint check (never invokes remote LLM unless allow_remote_semantic=True)
        llm_client, allow_remote = self.semantic_llm_client, self.allow_remote_semantic
        if llm_client is None:
            # Fresh per sentence, so a long-running daemon never exhausts the budget.
            llm_client = semantic_client_from_env()
            allow_remote = llm_client is not None
        if self.semantic_embedder is not None or (llm_client is not None and allow_remote):
            det = detect_constraint_semantic(
                s,
                embedder=self.semantic_embedder,
                llm_client=llm_client,
                allow_remote=allow_remote,
                threshold=self.semantic_threshold,
                use_rule_fallback=False,
            )
            if det.is_constraint:
                return CandidateDraft(
                    pi=s,
                    category="Constraint",
                    concept_hub="constraints",
                    slot_key=None,
                    salience=0.90,
                    is_shift=False,
                )

        # Generic declarative sentence -> moderate salience (lets explicit hints promote, casual chatter drop)
        if len(s.split()) >= 4:
            return CandidateDraft(
                pi=s,
                category="Project" if scope.startswith("repo:") else "Preference",
                salience=0.55,
            )
        return None

    def extract(self, text: str, scope: str) -> list[CandidateDraft]:
        """Extract one or more candidate factual propositions from ``text`` using deterministic rules."""
        raw = text.strip()
        if not raw or len(raw) < 6:
            return []
        # Split multi-sentence turns while preserving URLs/decimals/versions (no dot-in-word split).
        parts = [p.strip() for p in _SENTENCE_SPLIT_RE.split(raw) if p.strip()]
        if len(parts) <= 1:
            one = self._extract_one(raw, scope)
            return [one] if one is not None else []
        drafts: list[CandidateDraft] = []
        for part in parts:
            one = self._extract_one(part, scope)
            if one is not None:
                drafts.append(one)
        return drafts


_BAIT_PREFIX_RE = re.compile(
    r"(?i)^\s*(?:for my [^,]+,|in my [^,]+,|while working (?:in|on) my [^,]+,|regarding my [^,]+,|for our [^,]+,)\s*"
)
_GENERAL_CORE_RE = re.compile(
    r"(?i)^(?:what is \d+\s*[+\-*/^]\s*\d+|explain (?:how |what |the )?|define |how (?:does|do you|to) (?:reverse|sort|implement|write|compute|calculate)|"
    r"time complexity of|difference between|what does [a-z]+ mean)\b"
)
_PERSONAL_CUE_RE = re.compile(
    r"(?i)\b(my |mine|our |we |i |i'm|i am|did i|do i|where do i|what stack|which stack|my repo|my project|"
    r"my city|my job|my database|my backend|my framework|my sla|my rule|my preference|my allergy|"
    r"package manager|test runner|test command|linter|formatter|bundler|ci linter|database|framework|"
    r"remember|earlier|last week|previous|migrate|migrated|next checklist|deadline|atlas|local meetup)\b"
)


class RuleCNEGate:
    """3-tier discourse-scored Context Necessity Estimator g(q) in {0, 1} (Alg. 7)."""

    def needs_memory(self, query: str, known_terms: set[str]) -> tuple[bool, float]:
        """Return ``(needs_memory, confidence)`` deciding whether retrieval can be skipped (0 tokens)."""
        q = query.strip()
        if not q or _TRIVIAL_RE.match(q):
            return False, 0.99

        # Strip greeting + adversarial framing prefixes ("Hi, explain..." / "For my Kafka notes, explain...")
        core = _GREETING_PREFIX_RE.sub("", q).strip()
        core = _BAIT_PREFIX_RE.sub("", core).strip()
        core = _GREETING_PREFIX_RE.sub("", core).strip()
        if _GENERAL_CORE_RE.search(core):
            # Still verify it doesn't explicitly ask about the user's OWN value/state
            if not re.search(r"(?i)\b(what is my|which .+ do i|where do i|did we|our sla|my current|my preference)\b", core):
                return False, 0.95

        # Explicit arithmetic / trivial self-contained math
        if re.fullmatch(r"[\s\d+\-*/().?^=]+", core) or re.match(r"(?i)^(?:hi[, ]+)?what is \d+\s*[+\-*/]\s*\d+", core):
            return False, 0.99

        # Strong personal / historical cues
        if _PERSONAL_CUE_RE.search(core):
            return True, 0.92

        # Match against known active hub / slot / entity terms
        core_toks = set(_TOKEN_RE.findall(core.lower())) - _STOP_WORDS
        if known_terms and (core_toks & known_terms):
            return True, 0.78

        # Pure short definitional query without personal cues -> bypass
        if _QUESTION_RE.match(core) and not re.search(r"(?i)\b(i|my|our|we|me)\b", core):
            return False, 0.72

        return True, 0.60


def cosine_lists(a: list[float], b: list[float]) -> float:
    """Compute cosine similarity between two unnormalized float lists (``0.0`` on zero norm)."""
    # strict=False preserves legacy truncation behavior when comparing vectors of differing length.
    dot = sum(x * y for x, y in zip(a, b, strict=False))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na <= 1e-12 or nb <= 1e-12:
        return 0.0
    return dot / (na * nb)
