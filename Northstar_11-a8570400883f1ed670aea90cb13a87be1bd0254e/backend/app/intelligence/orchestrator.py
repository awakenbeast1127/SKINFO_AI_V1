from __future__ import annotations

import asyncio
from dataclasses import dataclass
import logging
from typing import Literal

from pydantic import ValidationError

from app.intelligence.contracts import (
    StudentInputSnapshot,
    StudentUnderstandingProvider,
    UnderstandingProposal,
)
from app.intelligence.profile_model import StructuredStudentProfile
from app.intelligence.validation import merge_understanding_proposals

logger = logging.getLogger("skinfo.intelligence")

DiscoveryExecutionMode = Literal["transparent-rules", "hybrid"]


@dataclass(frozen=True)
class UnderstandingResolution:
    """Result of executing Layer 2 providers and Layer 4 validation/merge."""

    profile: StructuredStudentProfile
    mode: DiscoveryExecutionMode
    fallback_reason: str | None = None
    supplemental_accepted_count: int = 0
    dropped_ungrounded_count: int = 0


async def resolve_student_profile(
    snapshot: StudentInputSnapshot,
    *,
    deterministic_provider: StudentUnderstandingProvider,
    supplemental_provider: StudentUnderstandingProvider | None = None,
    timeout_seconds: float = 5.0,
) -> UnderstandingResolution:
    """Execute deterministic baseline unconditionally, then optional supplemental provider.

    Responsibilities:
    - Always runs deterministic_provider first to establish the M4.1 baseline.
    - Runs supplemental_provider under asyncio.wait_for(timeout=timeout_seconds).
    - NEVER catches asyncio.CancelledError or KeyboardInterrupt (propagates cleanly).
    - Logs provider failures safely (provider_name and error_type only; zero PII/secrets)
      and falls back deterministically to mode='transparent-rules'.
    - Delegates all provenance grounding, conflict detection, and profile merging to Layer 4.
    """
    deterministic_proposal = await deterministic_provider.understand(snapshot)

    if supplemental_provider is None:
        merged = merge_understanding_proposals(snapshot, deterministic_proposal)
        return UnderstandingResolution(
            profile=merged.profile,
            mode="transparent-rules",
            fallback_reason=None,
            supplemental_accepted_count=0,
            dropped_ungrounded_count=merged.dropped_ungrounded_count,
        )

    supplemental_proposal: UnderstandingProposal | None = None
    fallback_reason: str | None = None
    provider_name = getattr(supplemental_provider, "name", type(supplemental_provider).__name__)

    try:
        raw_proposal = await asyncio.wait_for(
            supplemental_provider.understand(snapshot),
            timeout=max(0.01, float(timeout_seconds)),
        )
        if not isinstance(raw_proposal, UnderstandingProposal):
            fallback_reason = "InvalidProposalType"
            logger.warning(
                "supplemental_understanding_fallback provider=%s error_type=%s",
                provider_name,
                fallback_reason,
            )
        else:
            supplemental_proposal = raw_proposal
    except TimeoutError:
        fallback_reason = "TimeoutError"
        logger.warning(
            "supplemental_understanding_fallback provider=%s error_type=%s",
            provider_name,
            fallback_reason,
        )
    except (ValidationError, Exception) as exc:
        # Note: asyncio.CancelledError and KeyboardInterrupt inherit from BaseException,
        # not Exception, so they propagate uncaught as required.
        fallback_reason = type(exc).__name__
        logger.warning(
            "supplemental_understanding_fallback provider=%s error_type=%s",
            provider_name,
            fallback_reason,
        )

    merged = merge_understanding_proposals(
        snapshot,
        deterministic_proposal,
        supplemental_proposal=supplemental_proposal,
    )

    if fallback_reason is None and merged.rejected_proposal_reason is not None:
        fallback_reason = merged.rejected_proposal_reason
        logger.warning(
            "supplemental_understanding_rejected provider=%s reason=%s",
            provider_name,
            fallback_reason,
        )

    mode: DiscoveryExecutionMode = (
        "hybrid"
        if fallback_reason is None and merged.supplemental_accepted_count > 0
        else "transparent-rules"
    )

    return UnderstandingResolution(
        profile=merged.profile,
        mode=mode,
        fallback_reason=fallback_reason,
        supplemental_accepted_count=merged.supplemental_accepted_count,
        dropped_ungrounded_count=merged.dropped_ungrounded_count,
    )
