from __future__ import annotations

from enum import Enum
import re
from typing import Any, Literal
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from pydantic import BaseModel, Field


class EvidenceCategory(str, Enum):
    MARKET_DEMAND = "market_demand"
    CUSTOMER_PROBLEMS = "customer_problems"
    COMPETITORS = "competitors"
    EMERGING_TRENDS = "emerging_trends"


_STOPWORDS = set("a about above after again against all am an and any are as at be because been before being below between both but by can could did do does doing down during each few for from further had has have having he her here hers herself him himself his how i if in into is it its itself just me more most my myself now of off on once only or other ought our ours ourselves out over own same she should so some such than that the their theirs them themselves then there these they this those through to too under until up very was we were what when where which while who whom why with would you your yours yourself yourselves also new one two use used using many well get see".split())
_NEGATION_MARKERS = set("not no never without cannot hardly barely scarcely neither nor nothing nowhere cant wont dont isnt arent wasnt werent didnt doesnt couldnt shouldnt wouldnt hasnt havent hadnt".split())
_GENERIC_TOPIC_VOCABULARY = set("business businesses automation platform platforms tool tools software solution solutions service services system systems app apps application applications product products work workflow workflows process processes best top good great technology technologies tech digital company companies industry industries team teams user users market online management way ways uses help helps need needs feature features approach overall choice choices simple easy make building available enterprise small option options popular modern suite firm firms client clients customer customers information task tasks operation operations operational routine repetitive data document documents report reports time productivity manual integration integrations crm builder builders code nocode no-code lowcode low-code sales lead leads marketing email emails support free pricing tier tiers plan plans automate automates automated automating build builds built manage manages managing streamline streamlines streamlined streamlining save saves saving saved integrate integrates integrated integrating".split())
_CLAIM_ACTION_VERBS = set("reduce reduces reduced reducing reduction eliminate eliminates eliminated eliminating cut cuts cutting save saves saved saving boost boosts boosted boosting accelerate accelerates accelerated accelerating lower lowers lowered lowering improve improves improved improving prevent prevents prevented preventing increase increases increased increasing drop drops dropped dropping shrink shrinks shrunk shrinking".split())
_PROMOTIONAL_RANKING_SIGNALS = ["top choice", "top choices", "best overall", "market leader", "market leaders", "top pick", "top picks", "clear winner", "number one", "#1", "gold standard"]
_SYNDICATION_MARKERS = ["reuters", "pr newswire", "business wire", "associated press", "globe newswire", "originally published on", "reprinted with permission", "syndicated from", "via ap", "pr inside", "newsfile"]
_COMPETITOR_CONTEXT_WORDS = set("tool tools platform platforms software app apps solution solutions provider providers alternative alternatives service services competitor competitors vendor vendors comparison comparisons compare comparing ranking rankings ranked evaluation workflow workflows suite".split())

# Signals are candidate vocabulary only. Market-demand classification additionally requires an
# observable empirical cue; broad phrases such as "market opportunity" are not sufficient.
CATEGORY_SIGNALS: dict[EvidenceCategory, list[str]] = {
    EvidenceCategory.MARKET_DEMAND: [
        "market size", "market growth", "cagr", "total addressable market", "tam",
        "industry revenue", "spending on", "hiring demand", "job openings", "market share",
        "projected to grow", "market demand", "revenue growth", "market opportunity",
        "annual growth", "demand for", "demand is growing", "customer demand",
        "adoption rate", "adoption rates", "business adoption", "small business adoption",
        "enterprise adoption", "technology adoption", "user adoption", "usage statistics",
        "spending trends", "investment in ai", "willingness to pay", "budget for automation", "budget allocation",
    ],
    EvidenceCategory.CUSTOMER_PROBLEMS: [
        "pain point", "pain points", "customer challenge", "struggle with", "bottleneck", "bottlenecks",
        "frustration", "frustrations", "inefficiency", "inefficiencies", "time-consuming",
        "unmet need", "complaint", "complaints", "barrier to entry", "high churn",
        "workflow friction", "customer problem", "user friction", "difficult to manage",
        "costly problem", "manual errors", "lack of integration",
    ],
    EvidenceCategory.COMPETITORS: [
        "competitor", "competitors", "market leader", "market leaders", "incumbent", "incumbents",
        "rival", "rivals", "market landscape", "alternative to", "alternatives to", "alternatives",
        "best alternatives", "top alternatives", "competitive landscape", "dominant player",
        "key players", "top vendor", "top vendors", "industry leaders", "direct competition",
        "competing with", "compared to competitor", "platform comparison", "tool comparison",
        "software comparison", "comparison", "comparisons", "compare", "comparing", "compared to",
        "ranked", "ranking", "rankings", "top ranked", "roundup", "buyers guide", "buyer's guide",
        "head-to-head", "side-by-side", "top choices", "top tools", "top platforms", "best overall",
        "top choice", "best platforms",
    ],
    EvidenceCategory.EMERGING_TRENDS: [
        "emerging trend", "emerging trends", "future of", "next-generation", "next-gen",
        "breakthrough", "breakthroughs", "technology shift", "generative ai", "ai-driven",
        "ai workflow", "forecast", "paradigm shift", "industry trend", "future outlook",
        "rapid rise of", "early adoption",
    ],
}


class ResearchSource(BaseModel):
    id: str
    title: str
    url: str
    snippet: str
    source_domain: str | None = None
    published_date: str | None = None
    provider_score: float | None = None


class MetadataCompleteness(BaseModel):
    has_title: bool
    has_url: bool
    has_snippet: bool
    has_publication_date: bool
    has_identifiable_domain: bool
    missing_fields: list[str] = Field(default_factory=list)
    is_complete: bool


class SourceTransparency(BaseModel):
    domain: str | None
    is_domain_identifiable: bool
    has_publication_date: bool
    provenance_rating: Literal["traceable", "partially_traceable", "untraceable"]


class SearchRelevance(BaseModel):
    provider: str = "tavily"
    raw_score: float | None = None
    interpretation: str = "Search engine query-relevance rank from provider; does not measure source reliability, credibility, or factual truth."


class FactualConfidence(BaseModel):
    status: Literal["not_assessed"] = "not_assessed"
    explanation: str = "Factual truth cannot be determined from search snippets, metadata completeness, or search ranking scores. Verification requires primary source inspection, independent data, and domain expertise."


class SourceQualityAssessment(BaseModel):
    source_id: str
    metadata_completeness: MetadataCompleteness
    source_transparency: SourceTransparency
    search_relevance: SearchRelevance
    factual_confidence: FactualConfidence = Field(default_factory=FactualConfidence)
    content_substance: Literal["meaningful", "minimal", "empty"]
    epistemic_note: str = "Metadata completeness reflects reporting hygiene and provenance traceability, not factual truth."


class CategorizedSource(BaseModel):
    source_id: str
    categories: list[EvidenceCategory] = Field(default_factory=list)
    matched_signals: dict[str, list[str]] = Field(default_factory=dict)
    is_uncategorised: bool = False
    uncategorised_reason: str | None = None
    has_promotional_claims: bool = False
    promotional_signals: list[str] = Field(default_factory=list)
    epistemic_caveat: str | None = None


class PreliminaryClaimCorroboration(BaseModel):
    claim_summary: str
    shared_key_terms: list[str]
    source_ids: list[str]
    distinct_domains: list[str]
    domain_count: int
    corroboration_status: Literal["preliminarily_corroborated", "topic_overlap", "potential_overlap", "uncorroborated_single_domain", "uncorroborated_syndicated_or_duplicate", "uncorroborated_insufficient_matches"]
    disclaimer: str = "Preliminary candidate match based on shared key content terms across distinct domains; lexical matching cannot establish semantic agreement or detect every contradiction, and does not constitute proof of truth."


class ResearchGap(BaseModel):
    category: EvidenceCategory | None = None
    gap_type: Literal["missing_category", "uncorroborated_claim", "low_transparency", "no_publication_dates"]
    description: str
    recommendation: str


class EvidenceAssessmentReport(BaseModel):
    query: str
    total_sources_received: int
    valid_sources_analyzed: int
    source_assessments: list[SourceQualityAssessment]
    categorised_sources: list[CategorizedSource]
    uncategorised_sources_count: int
    preliminary_corroborations: list[PreliminaryClaimCorroboration]
    topic_overlaps: list[PreliminaryClaimCorroboration] = Field(default_factory=list)
    research_gaps: list[ResearchGap]
    epistemic_disclaimer: str = "Evidence assessments evaluate observable metadata and preliminary lexical corroboration only. Snippets are research leads, not verified market conclusions. Factual confidence is explicitly not assessed."


def normalize_domain(url: str, explicit_domain: str | None = None) -> str | None:
    candidate = (explicit_domain or "").strip().lower()
    if not candidate and url:
        candidate = urlparse(url).netloc.lower()
    if ":" in candidate:
        candidate = candidate.split(":", 1)[0]
    candidate = candidate.removeprefix("www.").strip().strip(".")
    if "." in candidate and len(candidate) > 3 and not candidate.startswith("."):
        return candidate
    return None


_MULTI_PART_SUFFIXES = {"co.uk", "org.uk", "com.au", "net.au", "co.nz", "com.br", "co.in", "com.sg", "co.za"}

def _registrable_domain(domain: str) -> str:
    parts = domain.lower().split(".")
    if len(parts) >= 3 and ".".join(parts[-2:]) in _MULTI_PART_SUFFIXES:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:]) if len(parts) >= 2 else domain


def are_same_organization(d1: str | None, d2: str | None) -> bool:
    if not d1 or not d2:
        return False
    a, b = d1.lower().strip(), d2.lower().strip()
    return _registrable_domain(a) == _registrable_domain(b)


def canonicalize_url(raw_url: str) -> str:
    url = (raw_url or "").strip()
    if not url:
        return ""
    try:
        p = urlparse(url)
        params = [(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True)
                  if not k.lower().startswith("utm_") and k.lower() not in {"ref", "ref_src", "fbclid", "gclid"}]
        return urlunparse((p.scheme.lower(), p.netloc.lower(), p.path.rstrip("/") or "/", p.params, urlencode(params), ""))
    except Exception:
        return url.rstrip("/").lower()


def extract_content_tokens(text: str) -> set[str]:
    cleaned = text.lower().replace("'", "").replace("’", "")
    return {w for w in re.findall(r"[a-z0-9]+(?:-[a-z0-9]+)?", cleaned)
            if len(w) >= 3 and w not in _STOPWORDS and w not in _NEGATION_MARKERS and not w.isdigit()}


def extract_claim_phrases(text: str) -> set[str]:
    cleaned = text.lower().replace("'", "").replace("’", "")
    phrases: set[str] = set()
    for segment in re.split(r"[,;:.!?\n\r()\[\]\"/]+", cleaned):
        words = re.findall(r"[a-z0-9]+(?:-[a-z0-9]+)?", segment)
        for size in (2, 3, 4, 5):
            for i in range(len(words) - size + 1):
                window = words[i:i + size]
                if window[0] in _STOPWORDS | _NEGATION_MARKERS or window[-1] in _STOPWORDS | _NEGATION_MARKERS:
                    continue
                content = [w for w in window if w not in _STOPWORDS | _NEGATION_MARKERS and not w.isdigit()]
                specific = [w for w in content if w not in _GENERIC_TOPIC_VOCABULARY]
                if (any(w in _CLAIM_ACTION_VERBS for w in window) and specific) or (size >= 3 and len(specific) >= 2):
                    phrases.add(" ".join(window))
    return phrases


def extract_multiword_phrases(text: str, n_gram_size: int = 2) -> set[str]:
    return extract_claim_phrases(text)


def extract_metric_propositions(text: str) -> list[dict[str, Any]]:
    cleaned = text.lower().replace("'", "").replace("’", "")
    result = []
    for m in re.finditer(r"\b(\d+(?:\.\d+)?)\s*(%|\bpercent\b)", cleaned):
        context = cleaned[max(0, m.start() - 60):m.start()] + " " + cleaned[m.end():m.end() + 60]
        words = {w for w in re.findall(r"[a-z0-9]+", context) if len(w) >= 3 and w not in _STOPWORDS | _NEGATION_MARKERS and not w.isdigit()}
        result.append({"metric": f"{m.group(1)}%", "raw": m.group(0), "context_words": words})
    return result


def find_matching_metrics(props1: list[dict[str, Any]], props2: list[dict[str, Any]]) -> list[dict[str, Any]]:
    matches = []
    for a in props1:
        for b in props2:
            shared = a["context_words"] & b["context_words"]
            specific = shared - _GENERIC_TOPIC_VOCABULARY
            has_shared_predicate = bool(specific & _CLAIM_ACTION_VERBS)
            # A matching number plus one common noun is too weak. Require at least
            # two specific shared context terms and either a shared predicate or
            # three specific terms describing the measured subject/outcome.
            meaningful_alignment = len(specific) >= 2 and (has_shared_predicate or len(specific) >= 3)
            if a["metric"] == b["metric"] and meaningful_alignment:
                matches.append({"metric": a["metric"], "shared_context": sorted(specific)})
    return matches


def extract_quantitative_metrics(text: str) -> set[str]:
    return {x.replace(" ", "") for x in re.findall(r"\b\d+(?:\.\d+)?\s*(?:%|percent)\b", text.lower())}


def _detect_polarity_conflict(text1: str, text2: str) -> bool:
    words1 = set(re.findall(r"[a-z0-9]+(?:-[a-z0-9]+)?", text1.lower().replace("'", "")))
    words2 = set(re.findall(r"[a-z0-9]+(?:-[a-z0-9]+)?", text2.lower().replace("'", "")))
    return bool(words1 & _NEGATION_MARKERS) != bool(words2 & _NEGATION_MARKERS)


def is_syndicated_or_duplicate(s1: ResearchSource, s2: ResearchSource) -> bool:
    u1, u2 = canonicalize_url(s1.url), canonicalize_url(s2.url)
    if u1 and u2 and u1 == u2:
        return True
    t1, t2 = f"{s1.title} {s1.snippet}".lower(), f"{s2.title} {s2.snippet}".lower()
    if any(marker in t1 and marker in t2 for marker in _SYNDICATION_MARKERS):
        return True
    a, b = extract_content_tokens(t1), extract_content_tokens(t2)
    if len(a) < 8 or len(b) < 8:
        return False
    return len(a & b) / len(a | b) >= 0.70


def assess_source_metadata(source: ResearchSource) -> SourceQualityAssessment:
    has_title = bool(source.title.strip())
    has_url = source.url.strip().startswith(("http://", "https://"))
    has_snippet = bool(source.snippet.strip())
    has_date = bool(source.published_date and source.published_date.strip())
    domain = normalize_domain(source.url, source.source_domain)
    missing = [name for name, present in [("title", has_title), ("url", has_url), ("snippet", has_snippet), ("published_date", has_date), ("source_domain", domain is not None)] if not present]
    size = len(source.snippet.strip())
    substance: Literal["meaningful", "minimal", "empty"] = "meaningful" if size >= 50 else "minimal" if size >= 15 else "empty"
    provenance: Literal["traceable", "partially_traceable", "untraceable"] = "traceable" if domain and has_date else "partially_traceable" if domain else "untraceable"
    return SourceQualityAssessment(
        source_id=source.id,
        metadata_completeness=MetadataCompleteness(has_title=has_title, has_url=has_url, has_snippet=has_snippet, has_publication_date=has_date, has_identifiable_domain=domain is not None, missing_fields=missing, is_complete=not missing),
        source_transparency=SourceTransparency(domain=domain, is_domain_identifiable=domain is not None, has_publication_date=has_date, provenance_rating=provenance),
        search_relevance=SearchRelevance(raw_score=source.provider_score),
        factual_confidence=FactualConfidence(), content_substance=substance,
    )


def _has_empirical_demand_signal(text: str) -> bool:
    t = text.lower()
    # Percentages tied to adoption or a defined population are measurable indicators.
    if re.search(r"\b\d+(?:\.\d+)?%\s+(?:of\s+)?(?:small\s+businesses|businesses|companies|enterprises|users|organizations|workers|respondents|adoption)\b|\b(?:adoption|growth|spending)\s+(?:rate\s+)?(?:of\s+|reached\s+|at\s+)?\d+%\b", t):
        return True
    # A numeric value tied to a measurable market/economic indicator.
    if re.search(r"\b(?:market size|market growth|cagr|industry revenue|revenue growth|market share|job openings|hiring demand|spending|investment)\b.{0,45}(?:\$\s?\d|\d+(?:\.\d+)?\s?(?:billion|million|trillion|%|percent))", t):
        return True
    # Empirical reporting language plus a measurable demand/adoption subject.
    empirical = r"\b(?:survey|study|report|research|data)\b.{0,100}\b(?:found|finds|shows|showed|reveals|revealed|reports|reported|measured|estimates|estimated)\b|\b(?:found|finds|shows|showed|reveals|revealed|reports|reported|measured|estimates|estimated)\b.{0,100}\b(?:survey|study|report|research|data)\b"
    subject = r"\b(?:adoption|adopting|usage|spending|investment|willingness to pay|job openings|hiring|customer demand|market growth)\b"
    return bool(re.search(empirical, t) and re.search(subject, t))


def categorize_source(source: ResearchSource) -> CategorizedSource:
    text = f"{source.title} {source.snippet}"
    categories: list[EvidenceCategory] = []
    matched: dict[str, list[str]] = {}
    for category, signals in CATEGORY_SIGNALS.items():
        found = [sig for sig in signals if re.search(r"\b" + re.escape(sig) + r"\b", text, re.IGNORECASE)]
        if category == EvidenceCategory.MARKET_DEMAND and found and not _has_empirical_demand_signal(text):
            found = []
        if found:
            categories.append(category)
            matched[category.value] = found

    # A contextual adoption statistic is itself a measurable demand cue, even if the
    # exact phrase "adoption rate" does not appear in the source.
    adoption_stat = re.search(
        r"\b\d+(?:\.\d+)?%\s+(?:of\s+)?(?:small\s+businesses|businesses|companies|enterprises|users|organizations|workers|respondents|adoption)\b|\b(?:adoption|growth|spending)\s+(?:rate\s+)?(?:of\s+|reached\s+|at\s+)?\d+%\b",
        text, re.IGNORECASE,
    )
    if adoption_stat:
        if EvidenceCategory.MARKET_DEMAND not in categories:
            categories.append(EvidenceCategory.MARKET_DEMAND)
            matched[EvidenceCategory.MARKET_DEMAND.value] = []
        matched[EvidenceCategory.MARKET_DEMAND.value].append(adoption_stat.group(0).strip())

    vs_match = re.search(r"\b([A-Z][a-zA-Z0-9]+)\s+vs\.?\s+([A-Z][a-zA-Z0-9]+)\b", text)
    if vs_match and set(re.findall(r"[a-z0-9]+", text.lower())) & _COMPETITOR_CONTEXT_WORDS:
        if EvidenceCategory.COMPETITORS not in categories:
            categories.append(EvidenceCategory.COMPETITORS)
            matched[EvidenceCategory.COMPETITORS.value] = []
        matched[EvidenceCategory.COMPETITORS.value].append(f"{vs_match.group(1)} vs {vs_match.group(2)}")

    promo = [sig for sig in _PROMOTIONAL_RANKING_SIGNALS if re.search(r"\b" + re.escape(sig) + r"\b", text, re.IGNORECASE)]
    caveats = []
    if EvidenceCategory.COMPETITORS in categories and promo:
        caveats.append("Promotional rankings and vendor claims (e.g., 'top choice', 'market leader') represent commercial marketing assertions or platform guides, not independently verified benchmark rankings.")
    if EvidenceCategory.MARKET_DEMAND in categories and _has_empirical_demand_signal(text):
        caveats.append("Adoption figures, survey percentages, and spending trends represent reported cohort findings from specific samples, not verified population-wide truths.")
    return CategorizedSource(
        source_id=source.id, categories=categories, matched_signals=matched,
        is_uncategorised=not bool(categories),
        uncategorised_reason=None if categories else "Insufficient or non-matching signals to classify into market demand, customer problems, competitors, or emerging trends.",
        has_promotional_claims=bool(promo), promotional_signals=promo,
        epistemic_caveat=" ".join(caveats) or None,
    )


def detect_claim_corroboration(sources: list[ResearchSource]) -> tuple[list[PreliminaryClaimCorroboration], list[PreliminaryClaimCorroboration]]:
    corroborations: list[PreliminaryClaimCorroboration] = []
    overlaps: list[PreliminaryClaimCorroboration] = []
    for i, s1 in enumerate(sources):
        d1 = normalize_domain(s1.url, s1.source_domain)
        t1 = f"{s1.title} {s1.snippet}"
        tok1, phr1, met1 = extract_content_tokens(t1), extract_claim_phrases(t1), extract_metric_propositions(t1)
        for s2 in sources[i + 1:]:
            d2 = normalize_domain(s2.url, s2.source_domain)
            t2 = f"{s2.title} {s2.snippet}"
            shared = sorted(tok1 & extract_content_tokens(t2))
            if len(shared) < 3 or _detect_polarity_conflict(t1, t2):
                continue
            specific = [w for w in shared if w not in _GENERIC_TOPIC_VOCABULARY]
            generic = [w for w in shared if w in _GENERIC_TOPIC_VOCABULARY]
            phrases = sorted(phr1 & extract_claim_phrases(t2))
            metrics = find_matching_metrics(met1, extract_metric_propositions(t2))
            has_claim = bool(phrases or metrics)
            same_org = are_same_organization(d1, d2) or (canonicalize_url(s1.url) and canonicalize_url(s1.url) == canonicalize_url(s2.url))
            syndicated = is_syndicated_or_duplicate(s1, s2)
            domains = sorted({d for d in (d1, d2) if d})
            status = None
            target = corroborations
            if same_org or not d1 or not d2:
                status = "uncorroborated_single_domain" if has_claim else None
            elif syndicated:
                status = "uncorroborated_syndicated_or_duplicate" if has_claim else None
            elif has_claim and len(domains) >= 2:
                status = "preliminarily_corroborated"
            elif len(specific) >= 3:
                status, target = "potential_overlap", overlaps
            elif len(generic) >= 3 or len(shared) >= 3:
                status, target = "topic_overlap", overlaps
            if status:
                focus = (phrases[:2] + [m["metric"] for m in metrics[:1]] + specific[:3]) if has_claim else (specific or generic or shared)
                summary_prefix = "Shared focus on: " if has_claim else ("Shared concept vocabulary: " if status == "potential_overlap" else "Shared topic vocabulary: ")
                disclaimer = (
                    "Sources share specific domain vocabulary without a matching claim proposition or metric; this represents potential topic overlap, not corroboration."
                    if status == "potential_overlap" else
                    "Sources share broad topic or industry vocabulary, but lack specific shared multi-word assertions or claim phrases; this represents topic overlap, not corroboration."
                    if status == "topic_overlap" else
                    "Preliminary candidate match based on shared key content terms across distinct domains; lexical matching cannot establish semantic agreement or detect every contradiction, and does not constitute proof of truth."
                )
                target.append(PreliminaryClaimCorroboration(
                    claim_summary=summary_prefix + ", ".join(focus[:5]),
                    shared_key_terms=(specific or shared)[:8], source_ids=[s1.id, s2.id],
                    distinct_domains=domains, domain_count=len(domains), corroboration_status=status, disclaimer=disclaimer,
                ))
    return corroborations, overlaps


def identify_research_gaps(categorized: list[CategorizedSource], assessments: list[SourceQualityAssessment], corroborations: list[PreliminaryClaimCorroboration]) -> list[ResearchGap]:
    gaps: list[ResearchGap] = []
    found = {c for item in categorized for c in item.categories}
    for category in EvidenceCategory:
        if category not in found:
            name = category.value.replace("_", " ")
            gaps.append(ResearchGap(category=category, gap_type="missing_category", description=f"No retrieved evidence addresses {name}.", recommendation=f"Conduct a targeted search regarding {name} before drawing market or product conclusions."))
    without_date = [a.source_id for a in assessments if not a.metadata_completeness.has_publication_date]
    if without_date and len(without_date) / max(1, len(assessments)) >= 0.5:
        gaps.append(ResearchGap(category=None, gap_type="no_publication_dates", description=f"{len(without_date)} of {len(assessments)} sources lack an observable publication date.", recommendation="Verify source dates directly to ensure market figures and claims are timely."))
    for corr in corroborations:
        if corr.corroboration_status in {"uncorroborated_single_domain", "uncorroborated_syndicated_or_duplicate"}:
            gaps.append(ResearchGap(category=None, gap_type="uncorroborated_claim", description=f"Claim '{corr.claim_summary}' relies on a single domain, subdomain, or syndicated duplicates.", recommendation="Seek independent reporting from distinct publications to corroborate this claim."))
    return gaps


def evaluate_evidence(query: str, raw_sources: list[dict[str, Any]]) -> EvidenceAssessmentReport:
    parsed: list[ResearchSource] = []
    for idx, raw in enumerate(raw_sources):
        if not isinstance(raw, dict):
            continue
        title, url = str(raw.get("title") or "").strip(), str(raw.get("url") or "").strip()
        snippet = str(raw.get("snippet") or raw.get("content") or "").strip()
        if not (title or url or snippet):
            continue
        domain = raw.get("sourceDomain") or raw.get("source_domain") or normalize_domain(url)
        published = raw.get("publishedDate") or raw.get("published_date")
        score = raw.get("score") if isinstance(raw.get("score"), (int, float)) else None
        parsed.append(ResearchSource(id=str(raw.get("id") or f"src_{idx + 1}"), title=title, url=url, snippet=snippet, source_domain=domain, published_date=str(published) if published else None, provider_score=score))
    assessments = [assess_source_metadata(s) for s in parsed]
    categorized = [categorize_source(s) for s in parsed]
    corroborations, overlaps = detect_claim_corroboration(parsed)
    return EvidenceAssessmentReport(
        query=query, total_sources_received=len(raw_sources), valid_sources_analyzed=len(parsed),
        source_assessments=assessments, categorised_sources=categorized,
        uncategorised_sources_count=sum(x.is_uncategorised for x in categorized),
        preliminary_corroborations=corroborations, topic_overlaps=overlaps,
        research_gaps=identify_research_gaps(categorized, assessments, corroborations),
    )
