"""eris/error_types.py - Shared error type constants.

These constants are used by both the detection layer (eris/pipeline.py) and the
intervention layer (eris_intervention/session_bridge.py) to ensure consistent
error type handling across the stack.

ERROR_TYPE_NORMALIZATION maps classifier output types to intervention taxonomy.
NON_ERROR_TYPES identifies diagnostic categories that should not trigger interventions.
"""
from typing import Dict, Set

# phonological_omission has no separate intervention category in the Evidence Table
# (Section 5.1.3) - it gets folded into phonological_substitution since the same
# interventions address both. This is a design decision pending team confirmation.
ERROR_TYPE_NORMALIZATION: Dict[str, str] = {
    "phonological_omission": "phonological_substitution",
}

# word_substitution and insertion are NOT error types - they are internal diagnostic
# categories emitted by the classifier but should not trigger interventions.
# They are filtered out before error_profile tallying and intervention selection.
# A substituted word is still never left uncounted: fuse() in eris/pipeline.py always
# emits a phonological_substitution alongside each word_substitution - phone-confirmed
# when phone-level evidence exists, otherwise a word-level-only one (evidence ["asr"],
# reliability "low") - so dropping word_substitution here never drops the error itself.
NON_ERROR_TYPES: Set[str] = {"word_substitution", "insertion"}
