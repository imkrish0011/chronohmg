"""Shared constraint detection rules used by both RuleExtractor and the session harvester."""

from __future__ import annotations

import re

_CONSTRAINT_VERBS = (
    r"(?:touch|edit|modify|change|break|delete|remove|push|force[- ]?push|commit|alter|"
    r"overwrite|drop|use|give|suggest|write|log|store|expose|run|execute|apply|add|"
    r"install|upgrade|bump|rename|move|refactor|rewrite|migrate|deploy|merge|mutate|call)"
)

CONSTRAINT_RE: re.Pattern[str] = re.compile(
    r"(?i)("
    # Explicit colon-delimited labels (no trailing \b after ':' since whitespace follows ':')
    r"(?:^|[.;!?]\s*|\s)(?:constraint|invariant|restriction|policy)\s*:"
    r"|(?<!\w)rule\s*:"
    # Negative imperatives (English)
    rf"|\b(?:don'?t|do\s+not|must\s+not|shouldn'?t|should\s+not)\s+(?:ever\s+|even\s+|directly\s+|silently\s+)?{_CONSTRAINT_VERBS}\b"
    rf"|\bnever\s+(?:ever\s+|directly\s+)?{_CONSTRAINT_VERBS}\b"
    # Negative-subject modal prohibitions (avoids narrative 'Nobody noticed...')
    r"|\b(?:nobody|no\s+one|none\s+of\s+us|nothing(?:\s+(?:in|under)\s+\S+)?)\s+"
    r"(?:should|may|must|can|ought\s+to|(?:is|are)\s+allowed\s+to)\b"
    # Stative immutability predicates (avoids narrative 'froze briefly' / 'stays responsive')
    r"|\b(?:is|are|remains?|stays?)\s+(?:currently\s+)?"
    r"(?:frozen|locked|read[- ]only|untouched|unchanged|off[- ]limits|under\s+(?:a\s+)?(?:code\s+)?freeze|on\s+hold)\b"
    r"|\b(?:remains?|stays?)\s+(?:exactly\s+)?as\s+(?:it\s+is|they\s+are)\b"
    r"|\b(?:leave|keep)\s+(?:the\s+)?\S+(?:\s+\S+)?\s+(?:untouched|unchanged|frozen|locked|alone|as[- ]is|read[- ]only)\b"
    # Scope limits, freezes, and avoidance directives
    r"|\b(?:hands?\s+off|off[- ]limits|stay\s+away\s+from|code\s+freeze)\b"
    r"|\bfreezing\s+(?:the\s+)?\S+"
    r"|\bno\s+(?:edits|changes|modifications|updates|commits|touches)\s+(?:to|in|under|on)\b"
    r"|\bonly\s+(?:touch|edit|modify|change)\s+(?:files\s+)?(?:in|under)\b"
    r"|\brestrict\s+(?:edits|changes|modifications|updates|work)\s+(?:strictly\s+)?(?:to|in|under)\b"
    r"|\bstop\s+(?:giving|using|suggesting|writing|doing|touching|modifying|changing)\b"
    r"|\bavoid\s+(?:touching|editing|modifying|changing|altering|mutating|making\s+changes|running|executing|installing|adding|deleting|renaming)\b"
    r"|\bdefer\s+(?:refactoring|changing|editing|modifying|touching|migrating|rewriting)\b"
    r"|\bhold\s+off\s+on\s+(?:changing|editing|modifying|touching|refactoring|migrating|running)\b"
    # Hinglish / code-mixed Roman-Hindi constraint forms
    r"|\b(?:ko\s+)?(?:bilkul\s+|abhi\s+)?mat\s+"
    r"(?:chhedna|badalna|hatana|chalana|karna|daalna|lagana|touch|delete|edit|modify|run|change)\b"
    r"|\bko\s+nahi\s+(?:badalna|chhedna|hatana|chalana|touch|edit|modify|delete|change)\b"
    r"|\bkoi\s+(?:change|edit|badlav|modification)\s+nahi\b"
    r")"
)


def is_constraint_sentence(text: str) -> bool:
    """Return ``True`` when ``text`` expresses a prohibition, freeze, or scope constraint."""
    return bool(text and CONSTRAINT_RE.search(text))
