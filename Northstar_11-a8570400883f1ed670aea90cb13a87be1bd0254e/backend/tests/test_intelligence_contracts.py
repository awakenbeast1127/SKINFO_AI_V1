import asyncio
import dataclasses
import logging
import unittest
from typing import Any

from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.catalog import load_catalog
from app.discovery import discover_directions, discover_directions_with_providers
from app.intelligence import (
    PROFILE_SCHEMA_VERSION,
    PROVIDER_CONTRACT_VERSION,
    BaselineDirectionCandidate,
    ConditionalWillingnessSignal,
    DeterministicUnderstandingProvider,
    DirectionProposalOutput,
    DirectionProposalProvider,
    InterestSignal,
    ProposedDirectionCandidate,
    ProvenanceRef,
    RejectionSignal,
    StudentInputSnapshot,
    StudentUnderstandingProvider,
    UnderstandingProposal,
    baseline_candidate_from_catalog_item,
    merge_understanding_proposals,
    project_profile_to_scoring_signals,
    resolve_student_profile,
    snapshot_from_profile,
    verify_provenance_grounding,
)
from app.main import app as default_app
from app.main import create_app


class _MockSupplementalProvider:
    """In-memory mock supplemental provider used solely for M4.2 contract testing."""

    def __init__(
        self,
        *,
        name: str = "mock_supplemental",
        proposal: UnderstandingProposal | None = None,
        error: BaseException | None = None,
        delay_seconds: float = 0.0,
    ) -> None:
        self.name = name
        self.contract_version = PROVIDER_CONTRACT_VERSION
        self._proposal = proposal
        self._error = error
        self._delay_seconds = delay_seconds
        self.calls: list[StudentInputSnapshot] = []

    async def understand(self, snapshot: StudentInputSnapshot) -> UnderstandingProposal:
        self.calls.append(snapshot)
        if self._delay_seconds > 0:
            await asyncio.sleep(self._delay_seconds)
        if self._error is not None:
            raise self._error
        assert self._proposal is not None
        return self._proposal


class M42IntelligenceContractsTests(unittest.TestCase):
    def test_exact_deterministic_parity_with_m41_across_core_profiles(self):
        parity_profiles: list[tuple[str, dict[str, Any]]] = [
            ("empty_profile", {}),
            (
                "explicit_multi_interest_and_constraints",
                {
                    "interests": ["Design", "Psychology"],
                    "goalTypes": ["Build a career", "Explore possibilities"],
                    "technicalSkills": "Wireframing, User interviewing",
                    "weeklyHours": 3,
                    "equipment": "phone",
                    "budget": "tight",
                    "limitations": "Evening study only",
                },
            ),
            (
                "negated_and_cross_field_synonym",
                {
                    "discoveryPrompt": "I do not want coding.",
                    "industries": "software engineering",
                    "goalTypes": ["Create projects"],
                    "technicalSkills": "HTML and CSS, JavaScript basics",
                },
            ),
            (
                "mixed_positive_and_negative_clauses",
                {
                    "discoveryPrompt": "I dislike coding, although I enjoy biology.",
                    "goalTypes": ["Build a career"],
                },
            ),
            (
                "written_goal_contradiction_same_cue_multi_field",
                {
                    "discoveryPrompt": "I enjoy coding.",
                    "activities": "I do not want coding.",
                    "shortTermGoals": "I want to build coding skills.",
                },
            ),
            (
                "explicit_chip_contradicted_by_written_rejection",
                {
                    "interests": ["Technology"],
                    "discoveryPrompt": "I do not want coding.",
                    "goalTypes": ["Create projects"],
                },
            ),
            (
                "conditional_beginner_learning_intent",
                {
                    "discoveryPrompt": "I have no experience in finance, but I want to learn it.",
                    "weeklyHours": 2,
                    "equipment": "phone",
                    "budget": "tight",
                },
            ),
            (
                "unrelated_and_ambiguous_prompt",
                {
                    "discoveryPrompt": "I ate pasta and want something fun and good for the future.",
                },
            ),
        ]

        for label, profile in parity_profiles:
            with self.subTest(profile=label):
                m41_result = discover_directions(profile, max_directions=12)
                m42_result = asyncio.run(
                    discover_directions_with_providers(profile, max_directions=12)
                )
                self.assertEqual(m42_result["mode"], "transparent-rules")
                self.assertEqual(m42_result, m41_result)

    def test_verifiable_provenance_grounding_authenticates_excerpts_and_offsets(self):
        snapshot = snapshot_from_profile(
            {
                "interests": ["Design"],
                "discoveryPrompt": "I love visual storytelling and clean layouts.",
                "activities": "School robotics club",
            }
        )

        # 1. Valid verbatim excerpt in cited string field -> passes
        valid_sub = ProvenanceRef(
            source_field="discoveryPrompt",
            source_type="inferred_llm",
            evidence_excerpt="visual storytelling",
        )
        self.assertTrue(verify_provenance_grounding(valid_sub, snapshot))

        # 2. Valid verbatim excerpt with exact matching (span_start, span_end) -> passes
        start = snapshot.discovery_prompt.index("visual storytelling")
        end = start + len("visual storytelling")
        valid_span = ProvenanceRef(
            source_field="discoveryPrompt",
            source_type="inferred_llm",
            evidence_excerpt="visual storytelling",
            span_start=start,
            span_end=end,
        )
        self.assertTrue(verify_provenance_grounding(valid_span, snapshot))

        # 3. Non-empty source field with empty excerpt -> REJECTED when require_excerpt=True
        empty_excerpt = ProvenanceRef(
            source_field="discoveryPrompt",
            source_type="inferred_llm",
            evidence_excerpt="",
        )
        self.assertFalse(verify_provenance_grounding(empty_excerpt, snapshot, require_excerpt=True))

        # 4. Hallucinated excerpt not present in cited field -> REJECTED
        hallucinated = ProvenanceRef(
            source_field="discoveryPrompt",
            source_type="inferred_llm",
            evidence_excerpt="quantitative finance",
        )
        self.assertFalse(verify_provenance_grounding(hallucinated, snapshot))

        # 5. Mis-cited field: excerpt exists in `activities` but cites `discoveryPrompt` -> REJECTED
        miscited = ProvenanceRef(
            source_field="discoveryPrompt",
            source_type="inferred_llm",
            evidence_excerpt="robotics club",
        )
        self.assertFalse(verify_provenance_grounding(miscited, snapshot))
        self.assertTrue(
            verify_provenance_grounding(
                ProvenanceRef(
                    source_field="activities",
                    source_type="inferred_llm",
                    evidence_excerpt="robotics club",
                ),
                snapshot,
            )
        )

        # 6. Mismatched or out-of-bounds offsets -> REJECTED
        bad_offset = ProvenanceRef(
            source_field="discoveryPrompt",
            source_type="inferred_llm",
            evidence_excerpt="visual storytelling",
            span_start=0,
            span_end=10,
        )
        self.assertFalse(verify_provenance_grounding(bad_offset, snapshot))

        out_of_bounds = ProvenanceRef(
            source_field="discoveryPrompt",
            source_type="inferred_llm",
            evidence_excerpt="visual storytelling",
            span_start=0,
            span_end=999,
        )
        self.assertFalse(verify_provenance_grounding(out_of_bounds, snapshot))

        half_offset = ProvenanceRef(
            source_field="discoveryPrompt",
            source_type="inferred_llm",
            evidence_excerpt="visual storytelling",
            span_start=start,
            span_end=None,
        )
        self.assertFalse(verify_provenance_grounding(half_offset, snapshot))

        # 7. Tuple field (`interests`) supports excerpt matching and rejects offsets
        tuple_valid = ProvenanceRef(
            source_field="interests",
            source_type="inferred_llm",
            evidence_excerpt="Design",
        )
        self.assertTrue(verify_provenance_grounding(tuple_valid, snapshot))
        tuple_with_offset = ProvenanceRef(
            source_field="interests",
            source_type="inferred_llm",
            evidence_excerpt="Design",
            span_start=0,
            span_end=6,
        )
        self.assertFalse(verify_provenance_grounding(tuple_with_offset, snapshot))

    def test_layer4_merge_enforces_grounding_epistemic_priority_and_confirmed_fact_preservation(self):
        profile_input = {
            "interests": ["Design"],
            "discoveryPrompt": "I love building helpful campus clinics and avoiding heavy syntax.",
            "weeklyHours": 4,
            "equipment": "phone",
            "budget": "tight",
            "limitations": "Busy on weekdays",
        }
        snapshot = snapshot_from_profile(profile_input)
        det_provider = DeterministicUnderstandingProvider()
        det_proposal = asyncio.run(det_provider.understand(snapshot))

        # Supplemental provider proposes:
        # - Grounded medium-confidence Science inference (from "campus clinics") -> ACCEPTED
        # - Ungrounded Finance inference (hallucinated excerpt) -> DROPPED
        # - Grounded low-confidence Business inference -> ACCEPTED in profile, 0 score impact
        # - Grounded activity-level rejection ("heavy syntax") -> ACCEPTED in profile (scope="activity"),
        #   does NOT trigger field-level Technology blocking
        # - Attempts to claim confirmation="student_confirmed" -> COERCED to "system_inferred"
        start_clinic = snapshot.discovery_prompt.index("campus clinics")
        end_clinic = start_clinic + len("campus clinics")

        supplemental = UnderstandingProposal(
            provider_name="mock_semantic_adapter",
            proposed_inferred_interests=[
                InterestSignal(
                    topic="Science",
                    canonical_theme="Science",
                    confirmation="student_confirmed",  # Must be coerced to system_inferred
                    confidence="medium",
                    provenance=[
                        ProvenanceRef(
                            source_field="discoveryPrompt",
                            source_type="inferred_llm",
                            evidence_excerpt="campus clinics",
                            span_start=start_clinic,
                            span_end=end_clinic,
                            matched_evidence=["campus clinics"],
                        )
                    ],
                ),
                InterestSignal(
                    topic="Finance",
                    canonical_theme="Finance",
                    confirmation="system_inferred",
                    confidence="high",
                    provenance=[
                        ProvenanceRef(
                            source_field="discoveryPrompt",
                            source_type="inferred_llm",
                            evidence_excerpt="stock portfolio trading",  # Hallucinated!
                        )
                    ],
                ),
                InterestSignal(
                    topic="Business",
                    canonical_theme="Business",
                    confirmation="system_inferred",
                    confidence="low",
                    provenance=[
                        ProvenanceRef(
                            source_field="discoveryPrompt",
                            source_type="inferred_llm",
                            evidence_excerpt="campus clinics",
                        )
                    ],
                ),
            ],
            proposed_rejections=[
                RejectionSignal(
                    target="heavy syntax",
                    canonical_theme="Technology",
                    scope="activity",
                    strength="soft_dislike",
                    provenance=[
                        ProvenanceRef(
                            source_field="discoveryPrompt",
                            source_type="inferred_llm",
                            evidence_excerpt="avoiding heavy syntax",
                        )
                    ],
                )
            ],
            proposed_conditional_willingness=[
                ConditionalWillingnessSignal(
                    topic="Healthcare tools",
                    canonical_theme="Science",
                    condition="Interested when focused on campus clinics",
                    intent_kind="qualified_interest",
                    provenance=[
                        ProvenanceRef(
                            source_field="discoveryPrompt",
                            source_type="inferred_llm",
                            evidence_excerpt="campus clinics",
                        )
                    ],
                )
            ],
        )

        merge_res = merge_understanding_proposals(snapshot, det_proposal, supplemental)
        prof = merge_res.profile

        # Version & lightweight revision metadata
        self.assertEqual(prof.schema_version, PROFILE_SCHEMA_VERSION)
        self.assertEqual(prof.revision.base_schema_version, PROFILE_SCHEMA_VERSION)
        self.assertIn("deterministic_m41", prof.revision.provider_sources)
        self.assertIn("mock_semantic_adapter", prof.revision.provider_sources)

        # Student-confirmed facts and hard constraints preserved untouched
        self.assertEqual([e.topic for e in prof.explicit_interests], ["Design"])
        self.assertEqual(prof.explicit_interests[0].confirmation, "student_confirmed")
        self.assertEqual(prof.constraints.weekly_hours, 4)
        self.assertEqual(prof.constraints.equipment, "phone")
        self.assertEqual(prof.constraints.budget, "tight")
        self.assertEqual(prof.constraints.limitations, "Busy on weekdays")

        # Hallucinated Finance dropped; Science coerced to system_inferred; Business kept as low confidence
        self.assertEqual(merge_res.dropped_ungrounded_count, 1)
        inferred_by_topic = {sig.topic: sig for sig in prof.inferred_interests}
        self.assertNotIn("Finance", inferred_by_topic)
        self.assertIn("Science", inferred_by_topic)
        self.assertEqual(inferred_by_topic["Science"].confirmation, "system_inferred")
        self.assertIn("Business", inferred_by_topic)
        self.assertEqual(inferred_by_topic["Business"].confidence, "low")

        # Activity-level rejection preserved in profile contract without claiming field enforcement
        self.assertEqual(len(prof.rejections), 1)
        self.assertEqual(prof.rejections[0].scope, "activity")

        # Projection applies epistemic priority:
        # - Medium-confidence Science enters scoring
        # - Low-confidence Business does NOT enter scoring
        # - scope='activity' rejection does NOT enter field-level rejected_themes
        signals = project_profile_to_scoring_signals(prof, snapshot)
        self.assertEqual(signals["interests"], ["Design"])
        self.assertEqual(signals["inferred_theme_names"], ["Science"])
        self.assertEqual(signals["rejected_themes"], [])

    def test_supplemental_provider_cannot_erase_deterministic_rejection_and_detects_chip_conflict(self):
        # 1. Deterministic rejection stays enforced even when supplemental proposes positive coding
        snapshot = snapshot_from_profile(
            {
                "discoveryPrompt": "I do not want coding.",
            }
        )
        det_proposal = asyncio.run(DeterministicUnderstandingProvider().understand(snapshot))
        bad_override = UnderstandingProposal(
            provider_name="mock_override_attempt",
            proposed_inferred_interests=[
                InterestSignal(
                    topic="Technology",
                    canonical_theme="Technology",
                    confirmation="system_inferred",
                    confidence="high",
                    provenance=[
                        ProvenanceRef(
                            source_field="discoveryPrompt",
                            source_type="inferred_llm",
                            evidence_excerpt="coding",
                        )
                    ],
                )
            ],
        )
        merge_res = merge_understanding_proposals(snapshot, det_proposal, bad_override)
        signals = project_profile_to_scoring_signals(merge_res.profile, snapshot)
        self.assertIn("Technology", signals["rejected_themes"])
        self.assertEqual(signals["inferred_theme_names"], [])

        # 2. Supplemental grounded field rejection against explicit chip creates explicit conflict
        snap_chip = snapshot_from_profile(
            {
                "interests": ["Finance"],
                "discoveryPrompt": "I prefer avoiding balance sheets altogether.",
            }
        )
        det_chip = asyncio.run(DeterministicUnderstandingProvider().understand(snap_chip))
        sup_rej = UnderstandingProposal(
            provider_name="mock_conflict_detector",
            proposed_rejections=[
                RejectionSignal(
                    target="Finance",
                    canonical_theme="Finance",
                    scope="field",
                    strength="explicit_rejection",
                    provenance=[
                        ProvenanceRef(
                            source_field="discoveryPrompt",
                            source_type="inferred_llm",
                            evidence_excerpt="avoiding balance sheets",
                        )
                    ],
                )
            ],
        )
        merged_chip = merge_understanding_proposals(snap_chip, det_chip, sup_rej)
        self.assertEqual([e.topic for e in merged_chip.profile.explicit_interests], ["Finance"])
        self.assertTrue(merged_chip.profile.revision.has_pending_conflicts)
        self.assertTrue(
            any(
                c.kind == "explicit_interest_vs_rejection" and c.topic == "Finance"
                for c in merged_chip.profile.conflicts
            )
        )

        # 3. Supplemental grounded field rejection colliding with deterministic written-goal interest
        #    records written_goal_vs_rejection conflict instead of silently dropping the goal signal.
        snap_wg = snapshot_from_profile(
            {
                "discoveryPrompt": "I want to stay far away from software systems.",
                "shortTermGoals": "Build a Python study tracker.",
            }
        )
        det_wg = asyncio.run(DeterministicUnderstandingProvider().understand(snap_wg))
        sup_wg_rej = UnderstandingProposal(
            provider_name="mock_goal_conflict",
            proposed_rejections=[
                RejectionSignal(
                    target="Technology",
                    canonical_theme="Technology",
                    scope="field",
                    strength="explicit_rejection",
                    provenance=[
                        ProvenanceRef(
                            source_field="discoveryPrompt",
                            source_type="inferred_llm",
                            evidence_excerpt="stay far away from software systems",
                        )
                    ],
                )
            ],
        )
        merged_wg = merge_understanding_proposals(snap_wg, det_wg, sup_wg_rej)
        self.assertTrue(
            any(
                c.kind == "written_goal_vs_rejection" and c.topic == "Technology"
                for c in merged_wg.profile.conflicts
            )
        )
        wg_signals = project_profile_to_scoring_signals(merged_wg.profile, snap_wg)
        self.assertIn("Technology", wg_signals["rejected_themes"])
        self.assertIn("Technology", wg_signals["conflicted_written_goal_themes"])
        self.assertEqual(wg_signals["inferred_theme_names"], [])

    def test_orchestrator_handles_timeout_errors_and_propagates_cancellation(self):
        snapshot = snapshot_from_profile(
            {
                "discoveryPrompt": "Secret student detail about wanting biology research.",
            }
        )
        det_provider = DeterministicUnderstandingProvider()

        # 1. Provider exception -> safe fallback to transparent-rules, zero PII in logs
        failing_provider = _MockSupplementalProvider(
            name="mock_failing",
            error=RuntimeError("sensitive-token-xyz should never leak"),
        )
        with self.assertLogs("skinfo.intelligence", level=logging.WARNING) as cm:
            res_err = asyncio.run(
                resolve_student_profile(
                    snapshot,
                    deterministic_provider=det_provider,
                    supplemental_provider=failing_provider,
                    timeout_seconds=1.0,
                )
            )
        self.assertEqual(res_err.mode, "transparent-rules")
        self.assertEqual(res_err.fallback_reason, "RuntimeError")
        log_output = " ".join(cm.output)
        self.assertIn("mock_failing", log_output)
        self.assertIn("RuntimeError", log_output)
        self.assertNotIn("sensitive-token-xyz", log_output)
        self.assertNotIn("Secret student detail", log_output)

        # 2. Provider timeout -> safe fallback to transparent-rules
        slow_provider = _MockSupplementalProvider(
            name="mock_slow",
            proposal=UnderstandingProposal(provider_name="mock_slow"),
            delay_seconds=0.5,
        )
        with self.assertLogs("skinfo.intelligence", level=logging.WARNING):
            res_timeout = asyncio.run(
                resolve_student_profile(
                    snapshot,
                    deterministic_provider=det_provider,
                    supplemental_provider=slow_provider,
                    timeout_seconds=0.02,
                )
            )
        self.assertEqual(res_timeout.mode, "transparent-rules")
        self.assertEqual(res_timeout.fallback_reason, "TimeoutError")

        # 2b. Misbehaving provider returning non-UnderstandingProposal (e.g. None) falls back cleanly
        class _WrongTypeProvider:
            name = "mock_wrong_type"
            contract_version = PROVIDER_CONTRACT_VERSION

            async def understand(self, snap: StudentInputSnapshot) -> Any:
                return None

        with self.assertLogs("skinfo.intelligence", level=logging.WARNING):
            res_wrong = asyncio.run(
                resolve_student_profile(
                    snapshot,
                    deterministic_provider=det_provider,
                    supplemental_provider=_WrongTypeProvider(),  # type: ignore[arg-type]
                    timeout_seconds=1.0,
                )
            )
        self.assertEqual(res_wrong.mode, "transparent-rules")
        self.assertEqual(res_wrong.fallback_reason, "InvalidProposalType")

        # 3. Outer task cancellation (asyncio.CancelledError) MUST propagate, never swallowed
        async def _run_and_cancel() -> None:
            task = asyncio.create_task(
                resolve_student_profile(
                    snapshot,
                    deterministic_provider=det_provider,
                    supplemental_provider=_MockSupplementalProvider(
                        name="mock_cancellable",
                        proposal=UnderstandingProposal(provider_name="mock_cancellable"),
                        delay_seconds=5.0,
                    ),
                    timeout_seconds=10.0,
                )
            )
            await asyncio.sleep(0.02)
            task.cancel()
            await task

        with self.assertRaises(asyncio.CancelledError):
            asyncio.run(_run_and_cancel())

    def test_typed_candidate_contracts_and_pure_domain_boundaries(self):
        # 1. StudentInputSnapshot contains strictly domain fields (no HTTP/Request/Settings)
        field_names = {f.name for f in dataclasses.fields(StudentInputSnapshot)}
        for forbidden in ("http_client", "client", "request", "settings", "api_key"):
            self.assertNotIn(forbidden, field_names)

        # 2. BaselineDirectionCandidate converts all 12 catalog items cleanly and is frozen
        catalog_items = load_catalog()
        baseline_candidates = tuple(
            baseline_candidate_from_catalog_item(item) for item in catalog_items
        )
        self.assertEqual(len(baseline_candidates), 12)
        self.assertTrue(all(isinstance(c, BaselineDirectionCandidate) for c in baseline_candidates))
        self.assertTrue(all(c.origin == "curated_baseline" for c in baseline_candidates))
        with self.assertRaises(ValidationError):
            baseline_candidates[0].title = "Mutated"  # type: ignore[misc]

        # 3. ProposedDirectionCandidate enforces strict M6 contract bounds (extra="forbid")
        valid_proposal = ProposedDirectionCandidate(
            id="civic-climate-sensing",
            domainCluster="climate-hardware",
            title="Civic environmental sensing",
            description="Collecting and analyzing local air-quality and weather measurements for community awareness.",
            whyExplore="Connects practical environmental inquiry with accessible public data reporting.",
            skills=["Data cleaning", "Field observation", "Clear reporting"],
            paths=["Environmental data fellow"],
            experiment="Compare two public local air-quality station logs over one week and summarize differences.",
            interestTags=["Science", "Technology"],
            activityFacets=["field-observation", "data-analysis"],
            goalTags=["Create projects", "Explore possibilities"],
            learningPotential="High — builds quantitative scrutiny and civic communication.",
            practicalAccessibility="Accessible using free public environmental portals.",
            resourceProfile={"requiresComputer": False, "freeEntryAvailable": True},
            nextExplorationSteps=["Inspect one local environmental dataset."],
            uncertainties=["Local data coverage and student enjoyment remain untested."],
            provenance=[
                ProvenanceRef(
                    source_field="discoveryPrompt",
                    source_type="inferred_llm",
                    evidence_excerpt="local air quality",
                )
            ],
        )
        out = DirectionProposalOutput(
            provider_name="mock_future_proposer",
            proposed_directions=[valid_proposal],
        )
        self.assertEqual(out.proposed_directions[0].origin, "llm_proposed")

        # Reject missing uncertainties, bad slug id, >4 interestTags, and unknown extra keys
        bad_dict = valid_proposal.model_dump()
        with self.assertRaises(ValidationError):
            ProposedDirectionCandidate.model_validate({**bad_dict, "uncertainties": []})
        with self.assertRaises(ValidationError):
            ProposedDirectionCandidate.model_validate({**bad_dict, "id": "Invalid ID!"})
        with self.assertRaises(ValidationError):
            ProposedDirectionCandidate.model_validate(
                {**bad_dict, "interestTags": ["A", "B", "C", "D", "E"]}
            )
        with self.assertRaises(ValidationError):
            ProposedDirectionCandidate.model_validate({**bad_dict, "fitScore": 99})

        # Confirm Protocol runtime check works with minimal independent adapter
        self.assertIsInstance(DeterministicUnderstandingProvider(), StudentUnderstandingProvider)
        self.assertIsInstance(_MockSupplementalProvider(), StudentUnderstandingProvider)

        class _FutureMockProposer:
            name = "future_mock_proposer"
            contract_version = PROVIDER_CONTRACT_VERSION

            async def propose(
                self,
                profile: Any,
                baseline_candidates: tuple[BaselineDirectionCandidate, ...],
                max_proposals: int = 3,
            ) -> DirectionProposalOutput:
                return DirectionProposalOutput(provider_name=self.name, proposed_directions=[])

        self.assertIsInstance(_FutureMockProposer(), DirectionProposalProvider)

    def test_create_app_wiring_production_default_and_mock_supplemental_http_behavior(self):
        # 1. Production default app configures NO supplemental provider and uses curated baseline only
        self.assertIsNone(default_app.state.supplemental_understanding_provider)
        self.assertIsInstance(
            default_app.state.deterministic_understanding_provider,
            DeterministicUnderstandingProvider,
        )
        prod_client = TestClient(default_app)
        prod_resp = prod_client.post(
            "/api/v1/discovery/directions",
            json={"profile": {"discoveryPrompt": "I enjoy biology."}, "maxDirections": 6},
        )
        self.assertEqual(prod_resp.status_code, 200)
        prod_data = prod_resp.json()
        self.assertEqual(prod_data["mode"], "transparent-rules")
        self.assertTrue(all(d["origin"] == "curated_baseline" for d in prod_data["directions"]))

        # 2. Grounded supplemental mock returns mode="hybrid" while preserving denominator invariance
        grounded_mock = _MockSupplementalProvider(
            name="mock_grounded",
            proposal=UnderstandingProposal(
                provider_name="mock_grounded",
                proposed_inferred_interests=[
                    InterestSignal(
                        topic="Science",
                        canonical_theme="Science",
                        confirmation="system_inferred",
                        confidence="medium",
                        provenance=[
                            ProvenanceRef(
                                source_field="discoveryPrompt",
                                source_type="inferred_llm",
                                evidence_excerpt="studying soil ecosystems",
                                matched_evidence=["studying soil ecosystems"],
                            )
                        ],
                    )
                ],
            ),
        )
        hybrid_app = create_app(supplemental_understanding_provider=grounded_mock)
        hybrid_client = TestClient(hybrid_app)
        hybrid_resp = hybrid_client.post(
            "/api/v1/discovery/directions",
            json={
                "profile": {"discoveryPrompt": "I love studying soil ecosystems."},
                "maxDirections": 12,
            },
        )
        self.assertEqual(hybrid_resp.status_code, 200)
        hybrid_data = hybrid_resp.json()
        self.assertEqual(hybrid_data["mode"], "hybrid")
        self.assertEqual(
            {d["scoringMeta"]["effectiveDenominator"] for d in hybrid_data["directions"]}, {35}
        )
        sci = next(d for d in hybrid_data["directions"] if d["id"] == "science-civic-research")
        self.assertGreater(sci["fitScore"], 0)
        self.assertTrue(all(d["origin"] == "curated_baseline" for d in hybrid_data["directions"]))

        # 3. Ungrounded-only supplemental mock drops hallucination -> stays transparent-rules & 0% fit
        ungrounded_mock = _MockSupplementalProvider(
            name="mock_ungrounded",
            proposal=UnderstandingProposal(
                provider_name="mock_ungrounded",
                proposed_inferred_interests=[
                    InterestSignal(
                        topic="Finance",
                        canonical_theme="Finance",
                        confirmation="system_inferred",
                        confidence="high",
                        provenance=[
                            ProvenanceRef(
                                source_field="discoveryPrompt",
                                source_type="inferred_llm",
                                evidence_excerpt="hedge funds",  # Not in prompt!
                            )
                        ],
                    )
                ],
            ),
        )
        ungrounded_client = TestClient(
            create_app(supplemental_understanding_provider=ungrounded_mock)
        )
        ungrounded_resp = ungrounded_client.post(
            "/api/v1/discovery/directions",
            json={"profile": {"discoveryPrompt": "I ate pasta yesterday."}, "maxDirections": 12},
        )
        self.assertEqual(ungrounded_resp.status_code, 200)
        ungrounded_data = ungrounded_resp.json()
        self.assertEqual(ungrounded_data["mode"], "transparent-rules")
        self.assertTrue(all(d["fitScore"] == 0 for d in ungrounded_data["directions"]))

        # 4. Failing supplemental mock falls back cleanly to transparent-rules
        failing_client = TestClient(
            create_app(
                supplemental_understanding_provider=_MockSupplementalProvider(
                    name="mock_boom", error=RuntimeError("boom")
                )
            )
        )
        with self.assertLogs("skinfo.intelligence", level=logging.WARNING):
            fb_resp = failing_client.post(
                "/api/v1/discovery/directions",
                json={"profile": {"discoveryPrompt": "I enjoy biology."}, "maxDirections": 6},
            )
        self.assertEqual(fb_resp.status_code, 200)
        self.assertEqual(fb_resp.json()["mode"], "transparent-rules")
        self.assertEqual(fb_resp.json()["directions"][0]["id"], "science-civic-research")

    def test_m43_hybrid_activity_rejection_non_blocking_and_field_conflict_projection(self):
        # 1. Activity-scope rejection from grounded supplemental provider is exposed with
        #    scope='activity' in profileInsights.rejectedThemes without blocking field scoring.
        activity_mock = _MockSupplementalProvider(
            name="mock_activity_rejection",
            proposal=UnderstandingProposal(
                provider_name="mock_activity_rejection",
                proposed_rejections=[
                    RejectionSignal(
                        target="heavy syntax",
                        canonical_theme="Technology",
                        scope="activity",
                        strength="soft_dislike",
                        provenance=[
                            ProvenanceRef(
                                source_field="discoveryPrompt",
                                source_type="inferred_llm",
                                evidence_excerpt="avoiding heavy syntax",
                                matched_evidence=["heavy syntax"],
                            )
                        ],
                    )
                ],
            ),
        )
        activity_client = TestClient(
            create_app(supplemental_understanding_provider=activity_mock)
        )
        act_resp = activity_client.post(
            "/api/v1/discovery/directions",
            json={
                "profile": {
                    "interests": ["Technology"],
                    "discoveryPrompt": "I enjoy building small tools while avoiding heavy syntax.",
                },
                "maxDirections": 12,
            },
        )
        self.assertEqual(act_resp.status_code, 200)
        act_data = act_resp.json()
        self.assertEqual(act_data["mode"], "hybrid")
        self.assertEqual(act_data["profileInsights"]["conflicts"], [])
        self.assertEqual(len(act_data["profileInsights"]["rejectedThemes"]), 1)
        rej0 = act_data["profileInsights"]["rejectedThemes"][0]
        self.assertEqual(rej0["theme"], "heavy syntax")
        self.assertEqual(rej0["scope"], "activity")
        self.assertIn("does not block", rej0["note"].lower())
        web = next(d for d in act_data["directions"] if d["id"] == "indie-web-microtools")
        self.assertFalse(web["isRejectedContrast"])
        self.assertFalse(web["hasProfileConflict"])
        self.assertGreater(web["fitScore"], 0)

        # 2. Supplemental grounded field rejection against explicit chip projects conflict
        #    and sets isRejectedContrast + hasProfileConflict on the affected direction.
        field_conflict_mock = _MockSupplementalProvider(
            name="mock_field_conflict",
            proposal=UnderstandingProposal(
                provider_name="mock_field_conflict",
                proposed_rejections=[
                    RejectionSignal(
                        target="Finance",
                        canonical_theme="Finance",
                        scope="field",
                        strength="explicit_rejection",
                        provenance=[
                            ProvenanceRef(
                                source_field="discoveryPrompt",
                                source_type="inferred_llm",
                                evidence_excerpt="avoiding balance sheets",
                                matched_evidence=["balance sheets"],
                            )
                        ],
                    )
                ],
            ),
        )
        conflict_client = TestClient(
            create_app(supplemental_understanding_provider=field_conflict_mock)
        )
        conf_resp = conflict_client.post(
            "/api/v1/discovery/directions",
            json={
                "profile": {
                    "interests": ["Finance"],
                    "discoveryPrompt": "I prefer avoiding balance sheets altogether.",
                },
                "maxDirections": 12,
            },
        )
        self.assertEqual(conf_resp.status_code, 200)
        conf_data = conf_resp.json()
        self.assertEqual(conf_data["mode"], "hybrid")
        self.assertEqual(
            [r["theme"] for r in conf_data["profileInsights"]["rejectedThemes"]],
            ["Finance"],
        )
        self.assertEqual(conf_data["profileInsights"]["rejectedThemes"][0]["scope"], "field")
        self.assertEqual(len(conf_data["profileInsights"]["conflicts"]), 1)
        self.assertEqual(
            conf_data["profileInsights"]["conflicts"][0]["kind"],
            "explicit_interest_vs_rejection",
        )
        self.assertEqual(conf_data["profileInsights"]["conflicts"][0]["topic"], "Finance")
        fin = next(d for d in conf_data["directions"] if d["id"] == "data-storytelling-finance")
        self.assertTrue(fin["isRejectedContrast"])
        self.assertTrue(fin["hasProfileConflict"])
        self.assertEqual(fin["fitScore"], 0)

    def test_m43_mixed_clause_same_field_rejection_never_leaks_positive_cues_and_keeps_parity(self):
        cases = [
            (
                "positive_and_negative_same_theme_same_field",
                {"discoveryPrompt": "I like software tools, not coding."},
                ["coding"],
                "coding",
            ),
            (
                "multi_negative_clauses_lexicon_order",
                {"discoveryPrompt": "I hate coding. I also dislike software engineering."},
                ["software engineering", "coding", "software"],
                "software engineering",
            ),
        ]
        for label, profile, expected_cues, expected_excerpt in cases:
            with self.subTest(case=label):
                m41_res = discover_directions(profile, max_directions=12)
                m42_res = asyncio.run(
                    discover_directions_with_providers(profile, max_directions=12)
                )
                self.assertEqual(m42_res, m41_res)
                self.assertEqual(
                    m42_res["profileInsights"]["rejectedThemes"][0]["matchedCues"],
                    expected_cues,
                )
                # Verify DeterministicUnderstandingProvider excerpt is grounded inside the negative clause
                snap = snapshot_from_profile(profile)
                det_prop = asyncio.run(DeterministicUnderstandingProvider().understand(snap))
                rej_prov = det_prop.proposed_rejections[0].provenance[0]
                self.assertTrue(verify_provenance_grounding(rej_prov, snap))
                self.assertEqual(rej_prov.evidence_excerpt.lower(), expected_excerpt)
                self.assertEqual(rej_prov.matched_evidence, expected_cues)


if __name__ == "__main__":
    unittest.main()
