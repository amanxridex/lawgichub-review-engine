"""Structured client-side resolution (NO regex word matching; respects model & explicit request)."""
from __future__ import annotations

from typing import Any, Dict, Optional

from .models import SideResolution

_NEUTRAL_VALUES = {"neutral", "neutral review", "neutral / objective", "objective", "neither", "no side", "none"}


def resolve_side(
    case: Dict[str, Any],
    ai_side: Optional[Dict[str, Any]] = None,
) -> SideResolution:
    """Resolve `side` strictly from structured caller inputs or the model's semantic decision.

    Never overrides the model's `side` using document keyword/regex guessing.
    """
    req = case.get("request") or {}
    ctx = case.get("context") or {}
    cf = ctx.get("case_file") or case.get("case_file") or {}

    req_side = (req.get("side") or "").strip() if isinstance(req.get("side"), str) else ""
    cf_side = (cf.get("acting_for") or "").strip() if isinstance(cf.get("acting_for"), str) else ""

    # 1. Explicit UI / API party override ("Review it again for <party>" or case_file.acting_for)
    explicit = req_side or cf_side
    if explicit:
        if explicit.lower() in _NEUTRAL_VALUES:
            return SideResolution(
                reviewed_for=None,
                how="not_needed",
                other_side=None,
                reason="Explicitly requested neutral review without representing either party.",
                evidence="explicit_neutral",
                is_neutral=True,
            )
        src_field = "request.side" if req_side else "context.case_file.acting_for"
        other = (ai_side or {}).get("other_side")
        return SideResolution(
            reviewed_for=explicit,
            how="stated",
            other_side=other.strip() if isinstance(other, str) and other.strip() else None,
            reason=f"Explicitly stated in {src_field} as '{explicit}'.",
            evidence=src_field,
        )

    # 2. Respect the model's semantic reading of request, case_file, chat_so_far & documents
    if isinstance(ai_side, dict) and ai_side.get("how") in {"stated", "from_document", "assumed", "not_needed"}:
        how = str(ai_side["how"])
        reviewed_for = ai_side.get("reviewed_for")
        other_side = ai_side.get("other_side")
        reason = str(ai_side.get("reason") or "").strip()

        if how == "not_needed":
            return SideResolution(
                reviewed_for=None,
                how="not_needed",
                other_side=None,
                reason=reason or "Neutral review without an instructed party.",
                is_neutral=True,
            )

        if isinstance(reviewed_for, str):
            reviewed_for = reviewed_for.strip() or None
        else:
            reviewed_for = None

        if isinstance(other_side, str):
            other_side = other_side.strip() or None
        else:
            other_side = None

        if not reviewed_for and how in ("stated", "from_document", "assumed"):
            return SideResolution(
                reviewed_for=None,
                how="not_needed",
                other_side=None,
                reason=reason or "No specific party identified; reviewed neutrally.",
                is_neutral=True,
            )

        if how == "assumed" and not other_side:
            other_side = "the opposing party"

        return SideResolution(
            reviewed_for=reviewed_for,
            how=how,
            other_side=other_side,
            reason=reason or f"Side identified as '{reviewed_for}' ({how}).",
        )

    # 3. Safe offline/no-AI fallback
    return SideResolution(
        reviewed_for=None,
        how="not_needed",
        other_side=None,
        reason="No client side provided offline without AI review.",
        is_neutral=True,
    )
