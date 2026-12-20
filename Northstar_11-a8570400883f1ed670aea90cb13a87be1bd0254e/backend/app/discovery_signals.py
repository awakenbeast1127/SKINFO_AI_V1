from __future__ import annotations

import re
from typing import Any

# Conservative, explicit domain cues mapped to curated baseline interest themes.
# Generic/ambiguous words ("fun", "good", "help", "work", "people", "creative",
# "money", "ideas", "future") are intentionally excluded to avoid false positives.
_CONCEPT_LEXICON: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "Artificial Intelligence",
        (
            "artificial intelligence",
            "machine learning",
            "prompt engineering",
            "generative ai",
            "large language model",
            "neural network",
            "ai assistant",
            "ai workflow",
            "ai tools",
            "chatgpt",
            "llm",
        ),
    ),
    (
        "Technology",
        (
            "web development",
            "app development",
            "software engineering",
            "software development",
            "programming",
            "coding",
            "software",
            "frontend",
            "backend",
            "javascript",
            "python",
            "html",
            "css",
            "debugging",
            "no-code",
            "automation",
            "developer",
        ),
    ),
    (
        "Design",
        (
            "user experience",
            "user interface",
            "product design",
            "interface design",
            "graphic design",
            "visual design",
            "wireframing",
            "wireframe",
            "usability",
            "accessibility",
            "figma",
            "sketching",
            "illustration",
            "drawing",
            "ux",
            "ui",
        ),
    ),
    (
        "Science",
        (
            "public health",
            "climate change",
            "environmental",
            "environment",
            "sustainability",
            "healthcare",
            "biomedical",
            "biology",
            "chemistry",
            "physics",
            "medicine",
            "ecology",
            "scientific",
            "climate",
            "laboratory",
        ),
    ),
    (
        "Psychology",
        (
            "mental health",
            "human behavior",
            "human behaviour",
            "user interview",
            "learning experience",
            "behavioral",
            "behavioural",
            "psychology",
            "cognitive",
            "cognition",
            "motivation",
            "habits",
            "sociology",
        ),
    ),
    (
        "Finance",
        (
            "personal finance",
            "financial modeling",
            "financial analysis",
            "stock market",
            "bookkeeping",
            "accounting",
            "budgeting",
            "investing",
            "economics",
            "spreadsheet",
            "spreadsheets",
            "financial",
            "finance",
        ),
    ),
    (
        "Business",
        (
            "product management",
            "project management",
            "business analyst",
            "process mapping",
            "supply chain",
            "workflow optimization",
            "client communication",
            "operations",
            "consulting",
            "strategy",
        ),
    ),
    (
        "Entrepreneurship",
        (
            "small business",
            "digital product",
            "digital products",
            "side project",
            "indie maker",
            "entrepreneurship",
            "entrepreneur",
            "freelancing",
            "freelance",
            "startup",
            "founder",
            "solopreneur",
            "monetize",
        ),
    ),
    (
        "Writing",
        (
            "technical writing",
            "documentation",
            "copywriting",
            "storytelling",
            "journalism",
            "newsletter",
            "curriculum",
            "editorial",
            "blogging",
            "explainer",
            "essays",
            "writing",
        ),
    ),
    (
        "Content Creation",
        (
            "content creation",
            "video editing",
            "short-form video",
            "community building",
            "social media",
            "filmmaking",
            "podcasting",
            "livestream",
            "youtube",
            "podcast",
            "creator",
        ),
    ),
)

# High-frequency conversational words excluded from free-text context overlap
# so vague/ambiguous prose cannot accidentally match catalog descriptions.
GENERIC_CONTEXT_STOPWORDS = frozenset(
    {
        "about",
        "actually",
        "all",
        "also",
        "anything",
        "area",
        "areas",
        "around",
        "basic",
        "basics",
        "better",
        "big",
        "build",
        "building",
        "can",
        "career",
        "clear",
        "confused",
        "cool",
        "could",
        "create",
        "creating",
        "creative",
        "daily",
        "day",
        "different",
        "do",
        "doing",
        "enjoy",
        "everyday",
        "explore",
        "exploring",
        "fast",
        "faster",
        "feel",
        "field",
        "fields",
        "find",
        "first",
        "flexible",
        "focus",
        "fun",
        "future",
        "get",
        "getting",
        "goal",
        "goals",
        "good",
        "great",
        "group",
        "grow",
        "help",
        "helping",
        "hope",
        "hoping",
        "how",
        "idea",
        "ideas",
        "improve",
        "interest",
        "interested",
        "interesting",
        "job",
        "just",
        "keep",
        "know",
        "learn",
        "learning",
        "life",
        "like",
        "little",
        "long",
        "look",
        "looking",
        "lot",
        "love",
        "make",
        "making",
        "many",
        "may",
        "maybe",
        "meaningful",
        "more",
        "most",
        "much",
        "need",
        "new",
        "next",
        "nice",
        "now",
        "one",
        "online",
        "open",
        "option",
        "options",
        "other",
        "out",
        "own",
        "path",
        "paths",
        "people",
        "person",
        "personal",
        "plan",
        "possible",
        "practical",
        "problem",
        "problems",
        "project",
        "projects",
        "pursue",
        "real",
        "really",
        "right",
        "see",
        "short",
        "simple",
        "skill",
        "skills",
        "small",
        "something",
        "specific",
        "start",
        "starting",
        "step",
        "steps",
        "student",
        "students",
        "study",
        "stuff",
        "sure",
        "task",
        "tasks",
        "team",
        "teams",
        "test",
        "thing",
        "things",
        "think",
        "thinking",
        "time",
        "tool",
        "tools",
        "topic",
        "try",
        "trying",
        "two",
        "undecided",
        "understand",
        "unsure",
        "use",
        "useful",
        "using",
        "very",
        "want",
        "wanting",
        "way",
        "ways",
        "week",
        "weekly",
        "what",
        "where",
        "which",
        "while",
        "who",
        "will",
        "work",
        "working",
        "world",
        "would",
        "year",
        "years",
        "yet",
    }
)

_CLAUSE_SPLIT_RE = re.compile(
    r"[.!?\n;]+|(?=\b(?:but|however|although|except|without|rather than|instead of|avoid|avoiding)\b)",
    re.IGNORECASE,
)
_NEGATIVE_INTENT_RE = re.compile(
    r"(?<![a-z0-9-])(?:no|not|never|without|avoid|avoiding|dislike|disliking|hate|hating|"
    r"don't|dont|doesn't|doesnt|didn't|didnt|won't|wont|can't|cant|cannot|isn't|isnt|"
    r"aren't|arent|except|rather than|instead of|skip|skipping|zero|less interested|uninterested)(?![a-z0-9-])",
    re.IGNORECASE,
)
_POSITIVE_RESET_RE = re.compile(
    r"[,:—-]\s*(?:(?:and|so|though)\s+)?(?:i\s+|i'm\s+|im\s+)?(?:really\s+|mostly\s+)?"
    r"(?:enjoy|enjoying|love|loving|like|liking|prefer|preferring|"
    r"want|wanting|curious about|interested in|excited about|passionate about)\b",
    re.IGNORECASE,
)

# Direction-specific, genuinely actionable adaptations when student constraints apply.
_DIRECTION_EXPERIMENT_ADAPTATIONS: dict[str, dict[str, str]] = {
    "ai-productivity-tools": {
        "phone_or_none": (
            "On paper or in your phone notes, list the 5 study tasks that took longest this week, "
            "test one free mobile AI assistant on drafting a plan for just one task, and note every edit you still had to make."
        ),
        "limited_internet": (
            "Write down one recurring weekly study workflow offline first, then use a single brief online session "
            "to test two free AI prompts on that exact workflow and save the outputs locally to compare."
        ),
        "tight_time": (
            "In two 25-minute sessions this week, map one repetitive study task (Session 1) and test a single "
            "free AI prompt to speed it up, logging what saved time vs. what broke (Session 2)."
        ),
        "tight_budget": (
            "Use only free-tier browser AI tools on one real study-scheduling task for 3 days, comparing "
            "free outputs side by side without signing up for any paid plan."
        ),
    },
    "ai-content-automation": {
        "phone_or_none": (
            "Draft a 3-point summary of one lecture in your phone notes, use a free mobile tool to create "
            "two alternate hooks, and ask three classmates in person or by message which version was clearest."
        ),
        "limited_internet": (
            "Outline three short posts from one class topic offline in plain text, then polish and share one "
            "draft with three friends the next time you are online."
        ),
        "tight_time": (
            "Take one 30-minute block to turn a single class takeaway into two short post variations, "
            "and spend 15 minutes collecting honest feedback from two peers."
        ),
        "tight_budget": (
            "Use free built-in phone editing and free writing tools to produce one short explainer post "
            "from a lecture note and test clarity with three peers."
        ),
    },
    "student-digital-products": {
        "phone_or_none": (
            "Interview five classmates in person or via short voice notes about one recurring study frustration, "
            "group the top three pains in a notebook, and sketch a one-page solution on paper."
        ),
        "limited_internet": (
            "Run five in-person peer interviews on one study bottleneck and sketch a paper checklist or "
            "template prototype offline before building anything digital."
        ),
        "tight_time": (
            "Ask three classmates one focused question about their biggest revision bottleneck (15 minutes total), "
            "then spend 30 minutes writing a one-paragraph problem statement and paper mockup."
        ),
        "tight_budget": (
            "Validate a student problem using zero-cost peer conversations and a paper or free-doc prototype "
            "before spending anything on domains or software."
        ),
    },
    "ux-product-design": {
        "phone_or_none": (
            "Capture 3 screenshots of a confusing campus or study app screen on your phone, mark the friction points, "
            "sketch one cleaner screen on paper, and ask two classmates where they would tap first."
        ),
        "limited_internet": (
            "Audit one app screen you already use offline, draw three improved wireframes on paper, "
            "and run a 10-minute think-aloud walkthrough with two peers."
        ),
        "tight_time": (
            "Pick one cluttered screen from a study app, spend 30 minutes sketching a clearer version on paper, "
            "and run a 10-minute silent tap test with one classmate."
        ),
        "tight_budget": (
            "Sketch three improved app screens on paper or in a free Figma starter file and test them "
            "with two classmates without paying for design templates or courses."
        ),
    },
    "data-storytelling-finance": {
        "phone_or_none": (
            "In a notebook or phone notes, categorize your last 10 expenses into 3 buckets, calculate each "
            "category's percentage on your phone calculator, and write a 120-word summary of what stood out."
        ),
        "limited_internet": (
            "Track 10 sample student expenses in an offline spreadsheet or notebook, compute category shares, "
            "and write a 3-bullet decision memo explaining the biggest pattern."
        ),
        "tight_time": (
            "Spend 30 minutes entering 10 sample expenses into a 3-category table with percentage formulas, "
            "then 15 minutes writing a 3-sentence takeaway."
        ),
        "tight_budget": (
            "Use a free spreadsheet tool (Google Sheets or LibreOffice Calc) on a 15-row sample budget "
            "to compute category percentages and write a concise 150-word summary."
        ),
    },
    "science-civic-research": {
        "phone_or_none": (
            "Read one open public-health or climate summary chart on your phone or at a campus library, "
            "note who collected the data and when, and write three cautious takeaways plus two limitations."
        ),
        "limited_internet": (
            "Download one small open public-health or climate CSV/PDF report during an online window, "
            "then review its methodology and write three cautious findings offline."
        ),
        "tight_time": (
            "Split into two 30-minute sessions: Session 1 — locate one open public dataset and record its source, "
            "date, and collection method; Session 2 — write three cautious observations and two caveats."
        ),
        "tight_budget": (
            "Use only free open-access public repositories (government or university datasets) to examine one "
            "summary table and write three evidence-bounded observations."
        ),
    },
    "behavioral-product-research": {
        "phone_or_none": (
            "Ask four classmates in person how they start studying for a hard exam, jot their answers in a notebook "
            "or phone notes, and group them into triggers, blockers, and workarounds."
        ),
        "limited_internet": (
            "Conduct four short face-to-face conversations using five non-leading questions written on paper, "
            "then cluster recurring study-habit triggers and blockers offline."
        ),
        "tight_time": (
            "Run two 10-minute interviews with classmates about exam procrastination, then spend 25 minutes "
            "grouping their answers into triggers vs. blockers."
        ),
        "tight_budget": (
            "Use in-person peer interviews and a free document or paper sticky notes to synthesize "
            "behavioural triggers and workarounds at zero cost."
        ),
    },
    "editorial-technical-writing": {
        "phone_or_none": (
            "Write a 300-word beginner explanation of one concept you learned this week in a notebook or phone notes, "
            "have one friend read it, and highlight every sentence where they paused or asked a question."
        ),
        "limited_internet": (
            "Draft a 350-word beginner guide to a recent class topic offline, revise it once for plain language, "
            "and note every follow-up question one reader asks."
        ),
        "tight_time": (
            "Spend 30 minutes rewriting one confusing textbook paragraph into a clear 200-word step-by-step guide "
            "and 10 minutes testing clarity with one peer."
        ),
        "tight_budget": (
            "Draft and edit a 350-word beginner explainer in any free text editor or notebook, then refine it "
            "based on one reader's real confusion points."
        ),
    },
    "indie-web-microtools": {
        "phone_or_none": (
            "Sketch a single-screen student calculator (inputs, button, output, and 3 edge cases) on paper first, "
            "then book one 45-minute school or library computer session to build and test that exact page in plain HTML/JS."
        ),
        "limited_internet": (
            "Build a single self-contained local HTML/CSS/JS study-block calculator in a plain text editor offline "
            "and open it directly in your browser to test empty and extreme inputs."
        ),
        "tight_time": (
            "Scope a single-input calculator (such as a study-hour splitter) on paper in 20 minutes, "
            "then spend two 30-minute sessions coding and testing it with one friend."
        ),
        "tight_budget": (
            "Build a one-file HTML/CSS/JS study utility using a free local editor and browser — no paid hosting, "
            "frameworks, or courses required."
        ),
    },
    "community-creator-media": {
        "phone_or_none": (
            "Collect five genuinely helpful study links or tips in your phone notes with a 2-sentence summary each, "
            "share them in a small study chat, and note which item sparked the most follow-up questions."
        ),
        "limited_internet": (
            "Write two-sentence summaries for five useful class tips offline, then post the mini-digest once "
            "in a study group and track which item people actually ask about."
        ),
        "tight_time": (
            "Spend 35 minutes curating three high-signal tips on one narrow student topic with 2-sentence summaries "
            "and share them with a small study group for feedback."
        ),
        "tight_budget": (
            "Curate a 5-item topic digest in a free group chat or free newsletter draft and measure which item "
            "generates real replies before investing in any creator tools."
        ),
    },
    "sustainable-ops-analytics": {
        "phone_or_none": (
            "Observe one recurring campus club or local queue in person, time each step on your phone stopwatch, "
            "map the sequence on paper, and propose one zero-cost bottleneck fix."
        ),
        "limited_internet": (
            "Shadow one real campus or household process offline, count steps and wait times on paper, "
            "and draft a one-page bottleneck summary with one practical improvement."
        ),
        "tight_time": (
            "Spend 20 minutes observing one recurring campus or club workflow to spot the single longest wait step, "
            "then 25 minutes outlining one zero-cost change."
        ),
        "tight_budget": (
            "Map a local club or campus process using paper or a free spreadsheet and propose one zero-cost "
            "change that cuts rework without purchasing new software."
        ),
    },
    "no-code-service-studio": {
        "phone_or_none": (
            "Interview one campus club organizer in person or via voice note about how they collect event sign-ups, "
            "sketch a cleaner 4-field form on paper, and review it with them before building it on a shared computer."
        ),
        "limited_internet": (
            "Shadow one manual sign-up or booking process offline, write a clean one-page scope and form field list "
            "on paper, then build the free form in one brief online session."
        ),
        "tight_time": (
            "Spend 20 minutes asking one club or local organizer what slows down their sign-ups, then 30 minutes "
            "drafting a minimal 1-form flow on paper or in a free form builder."
        ),
        "tight_budget": (
            "Mock up a cleaner sign-up workflow for one campus club using only free-tier form and spreadsheet tools, "
            "avoiding paid automation plans during validation."
        ),
    },
}


def split_positive_clauses(text: str) -> list[str]:
    """Split free text into clauses and retain clauses/fragments without negation."""
    cleaned = str(text or "").strip()
    if not cleaned:
        return []
    return [part.strip() for part in _CLAUSE_SPLIT_RE.split(cleaned) if part.strip()]


def _is_negated_before(clause: str, match_start: int) -> bool:
    prefix = clause[:match_start]
    if not prefix:
        return False
    neg_matches = list(_NEGATIVE_INTENT_RE.finditer(prefix))
    if not neg_matches:
        return False
    last_neg = neg_matches[-1]
    # If a positive intent verb appears AFTER the negation cue (e.g. "not sure yet, I enjoy biology"),
    # do not suppress the positive phrase that follows it.
    pos_matches = list(_POSITIVE_RESET_RE.finditer(prefix[last_neg.end() :]))
    return not bool(pos_matches)


def extract_positive_text_for_overlap(text: str) -> str:
    """Return only non-negated clauses from free text for conservative token overlap."""
    kept: list[str] = []
    for clause in split_positive_clauses(text):
        neg_matches = list(_NEGATIVE_INTENT_RE.finditer(clause))
        if not neg_matches:
            kept.append(clause)
            continue
        last_neg = neg_matches[-1]
        pos_after = list(_POSITIVE_RESET_RE.finditer(clause[last_neg.end() :]))
        if pos_after:
            kept.append(clause[last_neg.end() + pos_after[0].start() :].strip())
    return " ".join(kept)


def extract_inferred_themes(
    *,
    explicit_interests: list[str],
    discovery_prompt: str = "",
    industries: str = "",
    activities: str = "",
    short_term_goals: str = "",
    long_term_goals: str = "",
    goal_other: str = "",
) -> list[dict[str, Any]]:
    """Conservatively infer domain themes from natural-language fields.

    Explicitly selected interests are never duplicated here; negated clauses and
    vague/ambiguous prose produce zero inferred themes.
    """
    explicit_norm = {str(x).strip().casefold() for x in explicit_interests if str(x).strip()}
    combined_sources = [
        discovery_prompt,
        industries,
        activities,
        short_term_goals,
        long_term_goals,
        goal_other,
    ]
    clauses: list[str] = []
    for source_text in combined_sources:
        clauses.extend(split_positive_clauses(source_text))

    if not clauses:
        return []

    inferred: list[dict[str, Any]] = []
    for theme_name, cues in _CONCEPT_LEXICON:
        if theme_name.casefold() in explicit_norm:
            continue
        matched_cues: list[str] = []
        seen_cues: set[str] = set()
        for cue in cues:
            pattern = re.compile(
                r"(?<![a-z0-9-])" + re.escape(cue) + r"(?![a-z0-9-])",
                re.IGNORECASE,
            )
            for clause in clauses:
                for match in pattern.finditer(clause):
                    if _is_negated_before(clause, match.start()):
                        continue
                    cue_key = cue.casefold()
                    if cue_key not in seen_cues:
                        seen_cues.add(cue_key)
                        matched_cues.append(cue)
                    break
                if cue.casefold() in seen_cues:
                    break
            if len(matched_cues) >= 4:
                break

        if matched_cues:
            cue_preview = ", ".join(f"'{c}'" for c in matched_cues[:3])
            inferred.append(
                {
                    "theme": theme_name,
                    "source": "inferred_natural_language",
                    "matchedCues": matched_cues[:4],
                    "note": (
                        f"Inferred from your wording ({cue_preview}) — "
                        "exploratory cue only, not a confirmed interest."
                    ),
                }
            )

    return inferred[:12]


def build_profile_insights(signals: dict[str, Any]) -> dict[str, Any]:
    """Build bounded, typed ProfileInsights separating explicit interests from NL inferences."""
    explicit_interests = list(signals.get("interests") or [])[:30]
    inferred_themes = list(signals.get("inferred_themes") or [])[:12]

    extracted_themes: list[dict[str, Any]] = []
    for interest in explicit_interests[:12]:
        extracted_themes.append(
            {
                "theme": interest,
                "source": "explicit_interest",
                "matchedCues": [],
                "note": "Selected directly in your profile interests.",
            }
        )
    for inferred in inferred_themes:
        if len(extracted_themes) >= 24:
            break
        extracted_themes.append(inferred)

    active_constraints: list[dict[str, Any]] = []
    hours = signals.get("weekly_hours")
    if isinstance(hours, int):
        if hours <= 3:
            active_constraints.append(
                {
                    "kind": "weekly_hours",
                    "level": "tight",
                    "label": f"{hours} hr(s)/week available",
                    "detail": "Tight weekly schedule — starter experiments are scoped to 20–30 minute micro-steps.",
                }
            )
        elif hours <= 7:
            active_constraints.append(
                {
                    "kind": "weekly_hours",
                    "level": "adaptable",
                    "label": f"{hours} hrs/week available",
                    "detail": "Moderate weekly schedule — aim for one focused milestone per week.",
                }
            )

    equipment = str(signals.get("equipment") or "")
    if equipment == "phone":
        active_constraints.append(
            {
                "kind": "equipment",
                "level": "constrained",
                "label": "Phone-first access",
                "detail": "Mainly using a phone — mobile-accessible steps and paper/library alternatives are prioritized.",
            }
        )
    elif equipment == "none":
        active_constraints.append(
            {
                "kind": "equipment",
                "level": "constrained",
                "label": "No reliable device access",
                "detail": "Offline reflection, peer interviews, and school/library access are prioritized first.",
            }
        )
    elif equipment == "limited":
        active_constraints.append(
            {
                "kind": "equipment",
                "level": "adaptable",
                "label": "Unreliable internet",
                "detail": "Offline-friendly drafts and saved reference guides are emphasized.",
            }
        )

    budget = str(signals.get("budget") or "")
    if budget == "tight":
        active_constraints.append(
            {
                "kind": "budget",
                "level": "adaptable",
                "label": "Free-only budget",
                "detail": "Zero-cost experiments and free tiers are prioritized over paid tools or courses.",
            }
        )

    limitations = str(signals.get("limitations") or "").strip()
    if limitations:
        preview = limitations if len(limitations) <= 120 else f"{limitations[:117].rstrip()}..."
        active_constraints.append(
            {
                "kind": "personal_consideration",
                "level": "noted",
                "label": "Personal considerations noted",
                "detail": f"Factoring in your context: {preview}",
            }
        )

    missing_signals: list[dict[str, Any]] = []
    if not explicit_interests and not inferred_themes:
        missing_signals.append(
            {
                "field": "interests",
                "label": "Interests not specified",
                "detail": "Select interest chips or describe what makes you curious to move beyond an open 0% baseline.",
            }
        )
    if not signals.get("goals") and not signals.get("short_term_goals") and not signals.get("long_term_goals"):
        missing_signals.append(
            {
                "field": "goals",
                "label": "Goals not specified",
                "detail": "Sharing short- or long-term goals helps distinguish career, project, and business directions.",
            }
        )
    if not signals.get("meaningful_skill_entries"):
        missing_signals.append(
            {
                "field": "skills",
                "label": "Existing skills not listed",
                "detail": "Adding current technical or non-technical skills sharpens known-skill vs. skill-gap estimates.",
            }
        )
    if hours is None:
        missing_signals.append(
            {
                "field": "weeklyHours",
                "label": "Weekly hours not set",
                "detail": "Adding realistic weekly hours unlocks time-feasibility pacing for experiments.",
            }
        )
    if equipment not in {"full", "limited", "phone", "none"}:
        missing_signals.append(
            {
                "field": "equipment",
                "label": "Device access not set",
                "detail": "Sharing computer/phone access adapts experiments to your actual hardware.",
            }
        )
    if budget not in {"none", "some", "tight"}:
        missing_signals.append(
            {
                "field": "budget",
                "label": "Budget preference not set",
                "detail": "Indicating budget constraints highlights zero-cost entry options.",
            }
        )

    if explicit_interests and inferred_themes:
        summary_note = (
            "Combines your explicitly selected interests with conservative exploratory cues inferred from "
            "your written notes. Inferred themes are suggestions to verify, not confirmed preferences."
        )
    elif inferred_themes:
        summary_note = (
            "No interest chips were selected; themes below were conservatively inferred from your written "
            "notes and should be treated as exploratory cues, not confirmed preferences."
        )
    elif explicit_interests:
        summary_note = "Grounded directly in your explicitly selected interests and profile answers."
    else:
        summary_note = (
            "No explicit interests or clear domain themes were detected yet; directions are shown as "
            "an open exploratory baseline with 0% profile fit."
        )

    return {
        "explicitInterests": explicit_interests,
        "inferredThemes": inferred_themes,
        "extractedThemes": extracted_themes[:24],
        "activeConstraints": active_constraints[:8],
        "missingSignals": missing_signals[:8],
        "summaryNote": summary_note,
    }


def build_adapted_experiment(item: dict[str, Any], signals: dict[str, Any]) -> str:
    """Return a concrete, direction-specific starter experiment adapted to active constraints."""
    base_experiment = str(item.get("experiment") or "").strip()
    direction_id = str(item.get("id") or "").strip()
    equipment = str(signals.get("equipment") or "")
    budget = str(signals.get("budget") or "")
    hours = signals.get("weekly_hours")
    limitations = str(signals.get("limitations") or "").strip()

    adaptations = _DIRECTION_EXPERIMENT_ADAPTATIONS.get(direction_id, {})

    chosen = base_experiment
    if equipment in {"phone", "none"} and "phone_or_none" in adaptations:
        chosen = adaptations["phone_or_none"]
    elif equipment == "limited" and "limited_internet" in adaptations:
        chosen = adaptations["limited_internet"]
    elif isinstance(hours, int) and hours <= 3 and "tight_time" in adaptations:
        chosen = adaptations["tight_time"]
    elif budget == "tight" and "tight_budget" in adaptations:
        chosen = adaptations["tight_budget"]
    elif not chosen:
        title = str(item.get("title") or "this direction").strip()
        skills = item.get("skills") or []
        lead_skill = str(skills[0]).strip() if skills else "a core foundational skill"
        chosen = (
            f"Run one small hands-on test in {title} focused on {lead_skill}, "
            "and write down two things that felt engaging vs. draining."
        )

    # Layer concrete time/budget/limitation guidance when multiple constraints coexist
    # without turning the adaptation into vague boilerplate.
    supplements: list[str] = []
    if equipment in {"phone", "none"} and isinstance(hours, int) and hours <= 3:
        supplements.append(
            f"Pace this across two 25-minute blocks to stay within your {hours} hr(s)/week window."
        )
    if budget == "tight" and equipment in {"phone", "none", "limited"}:
        supplements.append("Stick strictly to free tiers, open resources, or paper notes.")
    if limitations:
        supplements.append("Adjust the session timing around your stated personal considerations.")

    full_text = " ".join([chosen, *supplements]).strip()
    return full_text[:1000]
