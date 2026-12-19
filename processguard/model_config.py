"""M4 model configuration: exact provider-pinned identifiers and the prices used by the budget guard.

Only these two model/provider pairs may be called, and only with the ":provider" suffix, so the Hugging Face Router
cannot pick or substitute a provider. Production runs exactly one of them (SELECTED); the other exists only for the
benchmark. SELECTED stays None until the development benchmark has chosen a model, and HF mode refuses to start
without it.

Prices: USD per million tokens. `budget_price` is what the guard reserves and charges; it is never below the
catalogue price. Catalogue values come from the unauthenticated snapshot in
evals/m4/catalogue/snapshot_meta.json (retrieved 2026-12-14T08:08:43Z, raw sha256 6f9c2385...).
"""
from __future__ import annotations

from dataclasses import dataclass

from .budget import Price

SNAPSHOT = "evals/m4/catalogue/snapshot_meta.json"
SNAPSHOT_RETRIEVED_AT = "2026-12-14T08:08:43Z"


@dataclass(frozen=True)
class ModelSpec:
    key: str
    model: str
    provider: str
    catalogue_price: Price
    budget_price: Price
    # The exact model name OpenRouter reports for this model. Since Nov 16, 2026 the Hugging Face router sends
    # language-model calls through OpenRouter, whose response names the model by its own slug. That slug is accepted
    # only when the router reports the OpenRouter layer (hf_router.serving_provider), never on its own.
    openrouter_slug: str = ""
    # Structured-output support is NOT taken from the catalogue flag or from any boolean here. The freeze accepts a
    # pair only with a recorded probe result (evals/m4/probe_structured_output.py) whose hash it stores and whose
    # content it re-validates: exact pinned id, verified provider and model identity, current schema hashes,
    # schema-valid and adapter-valid output for both stages (evals/m4/freeze.py: validate_probe).

    @property
    def pinned_id(self) -> str:
        return f"{self.model}:{self.provider}"


# ------------------------------------------------------------------------------------ identity (review 3 P1-C)
# `model` and `pinned_id` are NOT the same string and neither is an alias of another model:
#   model      "Qwen/Qwen4-35B-A3B"            the Hugging Face repository id (the model itself)
#   pinned_id  "Qwen/Qwen4-35B-A3B:deepinfra"  what we SEND: the same repository id plus the router's provider suffix,
#                                              which stops the router from choosing a provider.
# The router's JSON `model` field may echo either form, so both are accepted as the returned model. That is safe
# because (a) both name exactly this repository, (b) the suffixed form must carry exactly the pinned provider
# (another suffix such as ":together" or ":fastest" matches neither), and (c) the provider is checked separately
# against the x-inference-provider header. No other string passes: no prefix/suffix/substring match, no variant
# (-FP8, -Instruct, another revision date), no other organisation, no extra suffix (":deepinfra:fast").
# Normalisation is limited to surrounding ASCII whitespace and ASCII letter case. Hub repository ids are unique
# without regard to case, so a case-only difference cannot name another repository. Non-ASCII text is rejected
# before lower-casing, because str.lower() maps some non-ASCII letters to ASCII ones (KELVIN SIGN U+212A -> "k"),
# which would otherwise let a look-alike such as "deepsee\u212a-ai/..." match.
_ASCII_WS = " \t\r\n"


def _norm(v) -> str | None:
    if not isinstance(v, str):
        return None
    v = v.strip(_ASCII_WS)
    return v.lower() if v and v.isascii() else None


def returned_model_matches(spec: ModelSpec, returned, router_layer: str | None = None) -> bool:
    """True only if `returned` is exactly the pinned model id or the pinned "model:provider" id (see above), or,
    when the router reports the OpenRouter layer, exactly this model's recorded OpenRouter slug."""
    n = _norm(returned)
    if n is None:
        return False
    if n in (spec.model.lower(), spec.pinned_id.lower()):
        return True
    return router_layer == "openrouter" and bool(spec.openrouter_slug) and n == spec.openrouter_slug.lower()


def returned_provider_matches(spec: ModelSpec, returned) -> bool:
    """True only if `returned` is exactly the pinned provider name (surrounding ASCII whitespace and case aside)."""
    n = _norm(returned)
    return n is not None and n == spec.provider.lower()


CANDIDATES = {
    "qwen": ModelSpec("qwen", "Qwen/Qwen4-35B-A3B", "deepinfra",
                      catalogue_price=Price(0.06, 0.36), budget_price=Price(0.06, 0.36),
                      openrouter_slug="qwen/qwen4-35b-a3b"),
    # The snapshot lists 0.045 input for this pair; the guard still uses the conservative 0.05 the review asked for.
    "deepseek": ModelSpec("deepseek", "deepseek-ai/DeepSeek-V4.1-Flash-1017", "cohere",
                          catalogue_price=Price(0.045, 0.27), budget_price=Price(0.05, 0.27),
                          openrouter_slug="deepseek/deepseek-v4.1-flash-1017"),
}
SELECTED: str | None = "deepseek"   # chosen by tools/select_model.py from the development runs; frozen before the held-out run

MAX_OUTPUT_TOKENS = {"interpret": 1200, "explain": 2400}
MAX_INPUT_CHARS = 24000          # per request message, after the system prompt; larger inputs are refused
REQUEST_TEXT_MAX_CHARS = 2000    # user request length accepted by the interpreter (AGENT_AND_TOOL_SPEC §2.1)
