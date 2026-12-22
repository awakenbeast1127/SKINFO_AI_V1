from __future__ import annotations

from dataclasses import dataclass, field
import re
from typing import Any, Literal

ClausePolarity = Literal["positive", "negative", "beginner_gap", "uncertain"]


@dataclass(frozen=True)
class ParsedClause:
    """Single clause with resolved polarity and originating profile field."""

    text: str
    polarity: ClausePolarity
    field_name: str = ""
    topic_tail: str = ""


@dataclass(frozen=True)
class ProfileLanguageAnalysis:
    """Unified single-pass natural-language analysis shared by inference and overlap."""

    clauses: tuple[ParsedClause, ...]
    inferred_themes: list[dict[str, Any]]
    rejected_themes: frozenset[str]
    rejected_cues: frozenset[str]
    positive_text_by_field: dict[str, str]
    conflicted_written_goal_themes: frozenset[str] = frozenset()
    rejected_cues_by_theme: dict[str, tuple[str, ...]] = field(default_factory=dict)


_WRITTEN_GOAL_FIELDS: frozenset[str] = frozenset(
    {"shortTermGoals", "longTermGoals", "goalOther"}
)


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
            "prompt writing",
            "prompting",
            "generative ai",
            "large language model",
            "neural network",
            "ai assistant",
            "ai workflow",
            "ai tool",
            "chatgpt",
            "llm",
            "ai",
        ),
    ),
    (
        "Technology",
        (
            "web development",
            "app development",
            "software engineering",
            "software development",
            "web utilities",
            "web utility",
            "web app",
            "technology",
            "tech",
            "programming",
            "programmer",
            "coding",
            "coder",
            "code",
            "software",
            "frontend",
            "front-end",
            "backend",
            "back-end",
            "full-stack",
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
            "visual hierarchy",
            "wireframing",
            "wireframe",
            "usability",
            "accessibility",
            "figma",
            "sketching",
            "illustration",
            "drawing",
            "designer",
            "design",
            "interface",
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
            "sustainable",
            "healthcare",
            "biomedical",
            "biology",
            "chemistry",
            "physics",
            "medicine",
            "ecology",
            "scientific",
            "science",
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
            "user interviewing",
            "user interview",
            "learning experience",
            "behavioral",
            "behavioural",
            "psychology",
            "cognitive",
            "cognition",
            "motivation",
            "habit",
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
            "budget",
            "spending",
            "expense",
            "investing",
            "investment",
            "economics",
            "spreadsheet",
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
            "workflow optimisation",
            "client communication",
            "operations",
            "operational",
            "consulting",
            "strategy",
            "business",
        ),
    ),
    (
        "Entrepreneurship",
        (
            "small business",
            "digital product",
            "side project",
            "indie maker",
            "campus service",
            "entrepreneurship",
            "entrepreneur",
            "freelancing",
            "freelance",
            "startup",
            "founder",
            "solopreneur",
            "monetize",
            "monetise",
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
            "journalist",
            "newsletter",
            "curriculum",
            "editorial",
            "blogging",
            "explainer",
            "tutorial",
            "essay",
            "writing",
            "writer",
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

_LEXICON_BY_THEME: dict[str, tuple[str, ...]] = dict(_CONCEPT_LEXICON)

_COMPILED_CONCEPT_LEXICON: tuple[tuple[str, tuple[tuple[str, re.Pattern[str]], ...]], ...] = tuple(
    (
        theme_name,
        tuple(
            (
                cue,
                re.compile(
                    r"(?<![a-z0-9-])"
                    + re.escape(cue)
                    + (r"s?" if len(cue) >= 4 and not cue.endswith("s") else "")
                    + r"(?![a-z0-9-])",
                    re.IGNORECASE,
                ),
            )
            for cue in cues
        ),
    )
    for theme_name, cues in _CONCEPT_LEXICON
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
        "appeal",
        "appeals",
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
        "only",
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

# Double negatives / litotes expressing openness rather than explicit disinterest
# (e.g., "I don't dislike design", "I don't hate finance", "not opposed to writing").
_DOUBLE_NEGATIVE_RE = re.compile(
    r"(?<![a-z0-9-])(?:don't|dont|do not|doesn't|doesnt|does not|didn't|didnt|did not|never|not)\s+"
    r"(?:dislike|disliking|hate|hating|mind|oppose|opposed to|against|avoid|rule out|object to)(?![a-z0-9-])",
    re.IGNORECASE,
)

# Clause segmentation:
# - Sentence boundaries (. ! ? ; newline)
# - Contrast / exclusion / neither-nor markers
# - Comma-prefixed negative clauses (excluding "not only" / "not just")
# - Coordinated predicate boundaries after "and" / "yet":
#     * Subject pronouns ("and I ...", "and I'm ...", "and I've ...", "and we ...")
#     * Auxiliary / copula / modal / negator starters ("and have ...", "and do not ...",
#       "and never ...", "and not ...")
#     * Unambiguous finite attitude verbs ("and enjoy ...", "and hate ...", "and dislike ...")
#   Noun-list coordination ("coding and finance", "biology and drawing") stays unsplit.
_COORDINATED_PREDICATE_STARTER = (
    r"(?:"
    r"(?:i|i'm|im|i've|ive|i'd|id|we|we're|we've|we'd)\b"
    r"|(?:not(?!\s+(?:only|just)\b)|never)\b"
    r"|(?:really\s+|also\s+|still\s+|definitely\s+|actually\s+|just\s+)?"
    r"(?:(?:don't|dont|do not|doesn't|doesnt|does not|didn't|didnt|did not|"
    r"won't|wont|can't|cant|cannot|wouldn't|wouldnt|would not|never|"
    r"not(?!\s+(?:only|just)\b))\s+)?"
    r"(?:have|has|had|haven't|havent|am|do|does|did|would|will|can|"
    r"don't|dont|doesn't|doesnt|didn't|didnt|won't|wont|can't|cant|cannot|wouldn't|wouldnt|"
    r"enjoy|love|like|prefer|want|hate|dislike|avoid|lack|skip|hope|"
    r"curious about|interested in|excited about|passionate about|"
    r"unsure about|undecided about|uninterested in)\b"
    r")"
)

_CLAUSE_SPLIT_RE = re.compile(
    r"[.!?\n;]+"
    r"|,\s*(?=(?:not(?!\s+(?:only|just)\b)|never|no|neither|nor|avoid|avoiding|dislike|hate)\b)"
    r"|(?=\b(?:but|however|although|though|whereas|while|except|without|rather than|instead of|neither|nor)\b)"
    r"|(?=\b(?:and|yet)\s+" + _COORDINATED_PREDICATE_STARTER + r")",
    re.IGNORECASE,
)

# Negation / rejection cues. "not" explicitly excludes positive correlatives ("not only", "not just").
_NEGATIVE_INTENT_RE = re.compile(
    r"(?<![a-z0-9-])(?:no|not(?!\s+(?:only|just)\b)|never|neither|nor|none of|without|"
    r"avoid|avoiding|dislike|disliking|hate|hating|pass on|rule out|ruling out|stay away from|"
    r"can't stand|cannot stand|not into|no interest in|zero interest in|"
    r"don't|dont|doesn't|doesnt|didn't|didnt|won't|wont|can't|cant|cannot|isn't|isnt|"
    r"aren't|arent|wouldn't|wouldnt|except|rather than|instead of|skip|skipping|zero|"
    r"less interested|uninterested)(?![a-z0-9-])",
    re.IGNORECASE,
)

# Explicit rejection / dislike cues (used to distinguish genuine disinterest from beginner gaps).
_EXPLICIT_REJECTION_RE = re.compile(
    r"(?<![a-z0-9-])(?:neither|nor|dislike|disliking|hate|hating|avoid|avoiding|"
    r"pass on|rule out|ruling out|stay away from|can't stand|cannot stand|not into|"
    r"no interest in|zero interest in|uninterested|less interested|"
    r"don't want|dont want|do not want|wouldn't want|wouldnt want|would not want|"
    r"don't like|dont like|do not like|not interested)(?![a-z0-9-])",
    re.IGNORECASE,
)

# Benign uncertainty / hesitation phrases ("not sure yet", "undecided whether ...").
_UNCERTAIN_CLAUSE_RE = re.compile(
    r"(?<![a-z0-9-])(?:not sure|unsure|undecided|no idea|don't know|dont know|do not know|"
    r"can't decide|cant decide|cannot decide|confused about)(?![a-z0-9-])",
    re.IGNORECASE,
)

# Comma/colon/dash-separated positive reset after a benign hesitation ("not sure yet, I enjoy biology").
_POSITIVE_RESET_RE = re.compile(
    r"[,:—-]\s*(?:(?:and|so|though)\s+)?(?:i\s+|i'm\s+|im\s+)?(?:really\s+|mostly\s+)?"
    r"(?:enjoy|enjoying|love|loving|like|liking|prefer|preferring|"
    r"want|wanting|curious about|interested in|excited about|passionate about)\b",
    re.IGNORECASE,
)

# Beginner / lack-of-experience phrasing (distinguished from lack of interest).
_LACK_OF_EXPERIENCE_RE = re.compile(
    r"(?<![a-z0-9-])(?:(?:no|zero|little|without|lack(?:ing)?)\s+(?:prior\s+|real\s+|hands-on\s+)?"
    r"(?:experience|background|skills?|knowledge|exposure)\s+(?:in|with|of)"
    r"|(?:never|haven't|havent|have not)\s+(?:tried|done|studied|used|learned|worked with|explored)"
    r"|(?:don't|dont|do not)\s+know\s+(?:much|anything)\s+about)(?![a-z0-9-])",
    re.IGNORECASE,
)

# Positive learning/exploration continuation following a beginner_gap clause.
_LEARNING_INTENT_RE = re.compile(
    r"\b(?:want|wanting|would like|like|love|hope|hoping|curious|eager|excited|open|ready|interested)\b.*"
    r"\b(?:learn|learning|try|trying|explore|exploring|start|starting|get into|study|studying|build|building)\b",
    re.IGNORECASE,
)

# Explicit rejection of learning a previously mentioned beginner-gap topic ("but I don't want to learn it").
_REJECTED_LEARNING_CONTINUATION_RE = re.compile(
    r"\b(?:learn|learning|try|trying|explore|exploring|pursue|pursuing|study|studying|do|doing)\s+(?:it|that|them|this)\b",
    re.IGNORECASE,
)

# Direction-specific, genuinely actionable adaptations when student constraints apply.
# "no_device" never assumes smartphone or personal laptop ownership.
# Hardware-specific free_notes ensure tight-budget additions never contradict device access.
_DIRECTION_EXPERIMENT_ADAPTATIONS: dict[str, dict[str, str]] = {
    "ai-productivity-tools": {
        "no_device": (
            "In a paper notebook, log the 5 study tasks that took longest this week, then use one 25-minute "
            "school or library computer session to test a free browser AI assistant on just one task and note what still needed human fixing."
        ),
        "phone": (
            "In your phone notes, list the 5 study tasks that took longest this week, "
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
        "free_note": "Use only free browser AI tiers without signing up for any paid subscriptions.",
    },
    "ai-content-automation": {
        "no_device": (
            "Draft a 3-point summary of one lecture and two alternate headlines in a paper notebook, "
            "then ask three classmates in person which version felt clearest before testing any digital publishing tool at a library computer."
        ),
        "phone": (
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
            "Use free built-in editing and writing tools to produce one short explainer post "
            "from a lecture note and test clarity with three peers."
        ),
        "free_note": "Use only free writing and editing tools with zero paid templates or scheduling plans.",
        "free_note_no_device": "Keep drafting zero-cost in a paper notebook and avoid paid creator tools.",
    },
    "student-digital-products": {
        "no_device": (
            "Interview four classmates in person (5 minutes each) about one recurring study frustration, "
            "group the top three pains in a paper notebook, and sketch a one-page solution on paper to review with them."
        ),
        "phone": (
            "Interview four classmates in person or via short voice notes about one recurring study frustration, "
            "group the top three pains in your phone notes, and sketch a one-page solution on paper."
        ),
        "limited_internet": (
            "Run four brief in-person peer interviews on one study bottleneck and sketch a paper checklist or "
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
        "free_note": "Keep validation strictly zero-cost using peer interviews and paper or free-doc mockups.",
    },
    "ux-product-design": {
        "no_device": (
            "Pick one campus form, notice board, or shared-computer app screen that confuses students, "
            "sketch three cleaner screen layouts on paper, and ask two classmates in person where they would look or tap first."
        ),
        "phone": (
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
        "free_note": "Use paper wireframes or Figma's free starter tier with no paid kits or courses.",
        "free_note_phone": "Keep the entire test free and zero-cost using paper sketches and built-in phone markup (no paid apps).",
        "free_note_no_device": "Keep the entire test free and zero-cost using paper and pen sketches only (no paid tools).",
    },
    "data-storytelling-finance": {
        "no_device": (
            "In a paper notebook, categorize 10 sample student expenses into 3 buckets, calculate each category's "
            "percentage share by hand or basic calculator, and write a 120-word summary of what stood out."
        ),
        "phone": (
            "In your phone notes, categorize your last 10 expenses into 3 buckets, calculate each "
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
        "free_note": "Use a free spreadsheet tool (Google Sheets or LibreOffice Calc) or a paper notebook at zero cost.",
        "free_note_phone": "Use your phone's built-in calculator and free notes app at zero cost.",
        "free_note_no_device": "Use paper notes and a basic calculator with zero upfront cost.",
    },
    "science-civic-research": {
        "no_device": (
            "During one 30-minute campus or public library visit, examine one open public-health or climate summary table, "
            "record who collected the data and when in a notebook, and write three cautious takeaways plus two limitations."
        ),
        "phone": (
            "Read one open public-health or climate summary chart on your phone, "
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
        "free_note": "Use only free open-access public datasets and university repositories.",
    },
    "behavioral-product-research": {
        "no_device": (
            "Ask three classmates in person how they start studying for a hard exam, jot their answers in a paper notebook, "
            "and group them into triggers, blockers, and workarounds."
        ),
        "phone": (
            "Ask three classmates in person or by message how they start studying for a hard exam, jot their answers in phone notes, "
            "and group them into triggers, blockers, and workarounds."
        ),
        "limited_internet": (
            "Conduct three short face-to-face conversations using five non-leading questions written on paper, "
            "then cluster recurring study-habit triggers and blockers offline."
        ),
        "tight_time": (
            "Run two 10-minute interviews with classmates about exam procrastination, then spend 25 minutes "
            "grouping their answers into triggers vs. blockers."
        ),
        "tight_budget": (
            "Use in-person peer interviews and a free document or paper notes to synthesize "
            "behavioural triggers and workarounds at zero cost."
        ),
        "free_note": "Conduct interviews with paper notes or free docs at zero cost.",
        "free_note_no_device": "Conduct interviews using paper notes only at zero cost.",
    },
    "editorial-technical-writing": {
        "no_device": (
            "Write a 300-word beginner explanation of one concept you learned this week in a paper notebook, "
            "have one friend read it, and underline every sentence where they paused or asked a question."
        ),
        "phone": (
            "Write a 300-word beginner explanation of one concept you learned this week in your phone notes, "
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
        "free_note": "Draft in a notebook or free local text editor with zero paid software.",
        "free_note_no_device": "Draft strictly in a paper notebook with zero software cost.",
    },
    "indie-web-microtools": {
        "no_device": (
            "Sketch a single-screen student calculator (inputs, button, output, and 3 edge cases) on paper first, "
            "then book one 30-minute school or library computer session to code and test that exact page in plain HTML/JS."
        ),
        "phone": (
            "Sketch a single-screen student calculator (inputs, button, output, and 3 edge cases) on paper or phone notes first, "
            "then book one 30-minute school or library computer session to build and test that exact page in plain HTML/JS."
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
        "free_note": "Use a free local editor and browser with zero paid hosting or courses.",
    },
    "community-creator-media": {
        "no_device": (
            "Collect five genuinely helpful study tips or textbook resources in a paper notebook with a 2-sentence summary each, "
            "share them on a study board or in a study group meeting, and note which item sparked the most follow-up questions."
        ),
        "phone": (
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
        "free_note": "Share your digest via a free group chat, study board, or free newsletter tier.",
        "free_note_no_device": "Share your paper digest on a campus study board or in person at zero cost.",
    },
    "sustainable-ops-analytics": {
        "no_device": (
            "Observe one recurring campus club or local queue in person, note step durations using a watch or wall clock, "
            "map the sequence on paper, and propose one zero-cost bottleneck fix."
        ),
        "phone": (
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
        "free_note": "Use paper process maps or a free spreadsheet with zero software spend.",
        "free_note_no_device": "Use paper process maps only with zero software spend.",
    },
    "no-code-service-studio": {
        "no_device": (
            "Interview one campus club organizer in person about how they collect event sign-ups, "
            "sketch a cleaner 4-field form on paper, and review it with them before building it in a free form tool on a library computer."
        ),
        "phone": (
            "Interview one campus club organizer in person or via voice note about how they collect event sign-ups, "
            "sketch a cleaner 4-field form on paper, and review it with them before building it in a free form tool."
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
        "free_note": "Use only free-tier form and spreadsheet tools with no paid automation plans.",
    },
}

_ALREADY_FREE_MENTION_RE = re.compile(
    r"\b(?:free|zero-cost|no paid|without paying|without signing up for any paid|without purchasing)\b",
    re.IGNORECASE,
)


def _normalize_litotes(text: str) -> str:
    """Replace unambiguous double negatives (e.g., 'don't dislike') with neutral positive phrasing."""
    return _DOUBLE_NEGATIVE_RE.sub("open to", text)


def _classify_single_clause(raw_clause: str, field_name: str = "") -> list[ParsedClause]:
    """Classify one segmented clause into one or more typed ParsedClause items."""
    clause = raw_clause.strip()
    if not clause:
        return []

    # 1. Lack-of-experience / beginner gap (without explicit dislike/rejection)
    lack_match = _LACK_OF_EXPERIENCE_RE.search(clause)
    if lack_match and not _EXPLICIT_REJECTION_RE.search(clause):
        topic_tail = clause[lack_match.end() :].strip(" ,;:-")
        return [
            ParsedClause(
                text=clause,
                polarity="beginner_gap",
                field_name=field_name,
                topic_tail=topic_tail,
            )
        ]

    # 2. Benign hesitation followed by a comma/colon/dash-separated positive preference
    #    (e.g. "I'm not sure yet, I enjoy biology and drawing")
    if _UNCERTAIN_CLAUSE_RE.search(clause) and not _EXPLICIT_REJECTION_RE.search(clause):
        reset_match = _POSITIVE_RESET_RE.search(clause)
        if reset_match:
            tail = clause[reset_match.start() :].lstrip(" ,:—-").strip()
            results = [ParsedClause(text=clause[: reset_match.start()].strip(), polarity="uncertain", field_name=field_name)]
            if tail:
                results.extend(_classify_single_clause(tail, field_name=field_name))
            return results
        return [ParsedClause(text=clause, polarity="uncertain", field_name=field_name)]

    # 3. Negated or explicitly rejected clause (handles pre-negation, neither/nor, and post-subject negation)
    if _NEGATIVE_INTENT_RE.search(clause):
        return [ParsedClause(text=clause, polarity="negative", field_name=field_name)]

    # 4. Positive / neutral informative clause
    return [ParsedClause(text=clause, polarity="positive", field_name=field_name)]


def parse_text_clauses(text: str, *, field_name: str = "") -> list[ParsedClause]:
    """Segment free text into polarity-annotated clauses with beginner-intent resolution.

    Handles:
    - neither/nor and post-subject negation ("Coding and finance do not appeal to me")
    - coordinated verb phrases ("I don't like coding and enjoy biology") vs noun lists
      ("I don't like coding and finance")
    - contrast conjunctions (but, although, though, however, except, without)
    - positive correlatives ("Not only coding but also finance interests me")
    - double negatives ("I don't dislike design")
    - beginner lack-of-experience vs. learning intent ("no experience in finance, but I want to learn it"
      vs. "no experience in finance, but I don't want to learn it" vs. bare "no experience in finance")
    """
    cleaned = _normalize_litotes(str(text or "").strip())
    if not cleaned:
        return []

    raw_parts = [part.strip() for part in _CLAUSE_SPLIT_RE.split(cleaned) if part.strip()]
    classified: list[ParsedClause] = []
    for part in raw_parts:
        classified.extend(_classify_single_clause(part, field_name=field_name))

    # Cross-clause resolution for beginner_gap clauses paired with an immediate continuation
    resolved: list[ParsedClause] = []
    for idx, clause in enumerate(classified):
        if clause.polarity == "beginner_gap" and clause.topic_tail:
            next_clause = classified[idx + 1] if idx + 1 < len(classified) else None
            if (
                next_clause is not None
                and next_clause.polarity == "positive"
                and _LEARNING_INTENT_RE.search(next_clause.text)
                and not _NEGATIVE_INTENT_RE.search(clause.topic_tail)
            ):
                resolved.append(
                    ParsedClause(
                        text=clause.topic_tail,
                        polarity="positive",
                        field_name=clause.field_name,
                    )
                )
                continue
            if (
                next_clause is not None
                and next_clause.polarity == "negative"
                and _REJECTED_LEARNING_CONTINUATION_RE.search(next_clause.text)
            ):
                # Explicitly rejected learning intention -> mark the prior topic as negative
                # so it cannot leak through any downstream cue or token overlap.
                resolved.append(
                    ParsedClause(
                        text=clause.topic_tail,
                        polarity="negative",
                        field_name=clause.field_name,
                    )
                )
                continue
        resolved.append(clause)

    return resolved


def _extract_cues_from_clauses(
    clauses: list[ParsedClause], *, target_polarity: ClausePolarity
) -> dict[str, tuple[list[str], list[str]]]:
    """Return {theme_name: (matched_cues, source_fields)} for clauses of a given polarity."""
    found: dict[str, tuple[list[str], list[str]]] = {}
    matching_clauses = [c for c in clauses if c.polarity == target_polarity]
    if not matching_clauses:
        return found

    all_matching_fields = {c.field_name for c in matching_clauses if c.field_name}

    for theme_name, compiled_cues in _COMPILED_CONCEPT_LEXICON:
        cues_list: list[str] = []
        seen_cues: set[str] = set()
        fields_list: list[str] = []
        seen_fields: set[str] = set()
        for cue, pattern in compiled_cues:
            cue_key = cue.casefold()
            for clause in matching_clauses:
                if pattern.search(clause.text):
                    if cue_key not in seen_cues and len(cues_list) < 4:
                        seen_cues.add(cue_key)
                        cues_list.append(cue)
                    if clause.field_name and clause.field_name not in seen_fields:
                        seen_fields.add(clause.field_name)
                        fields_list.append(clause.field_name)
            if len(cues_list) >= 4 and all_matching_fields.issubset(seen_fields):
                break
        if cues_list:
            found[theme_name] = (cues_list, fields_list)
    return found


def _strip_rejected_terms(text: str, rejected_terms: frozenset[str]) -> str:
    if not text or not rejected_terms:
        return text
    sanitized = text
    for term in sorted(rejected_terms, key=len, reverse=True):
        plural_suffix = r"s?" if len(term) >= 4 and not term.endswith("s") else ""
        sanitized = re.sub(
            r"(?<![a-z0-9-])" + re.escape(term) + plural_suffix + r"(?![a-z0-9-])",
            " ",
            sanitized,
            flags=re.IGNORECASE,
        )
    return " ".join(sanitized.split())


def _expand_rejected_lexicon_terms(
    rejected_themes: frozenset[str],
    negative_by_theme: dict[str, tuple[list[str], list[str]]],
) -> frozenset[str]:
    """Expand explicitly rejected themes to their complete concept lexicon.

    Prevents synonymous vocabulary in another profile field (e.g., 'software engineering'
    after rejecting 'coding') from re-entering positive token overlap, without affecting
    unrelated themes.
    """
    expanded: set[str] = set()
    for theme_name in rejected_themes:
        expanded.add(theme_name)
        expanded.update(_LEXICON_BY_THEME.get(theme_name, ()))
        neg_cues, _ = negative_by_theme.get(theme_name, ([], []))
        expanded.update(neg_cues)
    return frozenset(expanded)


def analyze_profile_language(
    *,
    explicit_interests: list[str],
    discovery_prompt: str = "",
    industries: str = "",
    activities: str = "",
    short_term_goals: str = "",
    long_term_goals: str = "",
    goal_other: str = "",
) -> ProfileLanguageAnalysis:
    """Perform unified, single-pass polarity analysis across all natural-language profile fields.

    Guarantees:
    - Theme inference and per-field positive overlap share the exact same clause parser.
    - Explicitly rejected themes/cues in any field are suppressed conservatively from both
      inferred themes and per-field positive overlap texts.
    - Beginner gaps (lack of experience) never erase positive interests in other clauses/fields.
    """
    explicit_norm = {str(x).strip().casefold() for x in explicit_interests if str(x).strip()}
    field_sources: tuple[tuple[str, str], ...] = (
        ("discoveryPrompt", discovery_prompt),
        ("industries", industries),
        ("activities", activities),
        ("shortTermGoals", short_term_goals),
        ("longTermGoals", long_term_goals),
        ("goalOther", goal_other),
    )

    all_clauses: list[ParsedClause] = []
    positive_parts_by_field: dict[str, list[str]] = {name: [] for name, _ in field_sources}
    for field_name, source_text in field_sources:
        parsed = parse_text_clauses(source_text, field_name=field_name)
        all_clauses.extend(parsed)
        for clause in parsed:
            if clause.polarity == "positive":
                positive_parts_by_field[field_name].append(clause.text)

    if not all_clauses:
        return ProfileLanguageAnalysis(
            clauses=(),
            inferred_themes=[],
            rejected_themes=frozenset(),
            rejected_cues=frozenset(),
            positive_text_by_field={name: "" for name, _ in field_sources},
        )

    positive_by_theme = _extract_cues_from_clauses(all_clauses, target_polarity="positive")
    negative_by_theme = _extract_cues_from_clauses(all_clauses, target_polarity="negative")

    rejected_themes = frozenset(negative_by_theme.keys())
    rejected_cues_by_theme = {
        theme_name: tuple(cues[:4])
        for theme_name, (cues, _) in negative_by_theme.items()
    }
    rejected_cues = _expand_rejected_lexicon_terms(rejected_themes, negative_by_theme)
    conflicted_written_goal_themes = frozenset(
        theme_name
        for theme_name in rejected_themes
        if theme_name in positive_by_theme
        and (
            (set(positive_by_theme[theme_name][1]) | set(negative_by_theme[theme_name][1]))
            & _WRITTEN_GOAL_FIELDS
        )
    )

    inferred: list[dict[str, Any]] = []
    for theme_name, _ in _CONCEPT_LEXICON:
        if theme_name.casefold() in explicit_norm:
            continue
        pos_entry = positive_by_theme.get(theme_name)
        if not pos_entry or theme_name in rejected_themes:
            continue
        matched_cues, source_fields = pos_entry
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
                "_sourceFields": source_fields,
            }
        )

    positive_text_by_field = {
        field_name: _strip_rejected_terms(" ".join(parts), rejected_cues)
        for field_name, parts in positive_parts_by_field.items()
    }

    return ProfileLanguageAnalysis(
        clauses=tuple(all_clauses),
        inferred_themes=inferred[:12],
        rejected_themes=rejected_themes,
        rejected_cues=rejected_cues,
        positive_text_by_field=positive_text_by_field,
        conflicted_written_goal_themes=conflicted_written_goal_themes,
        rejected_cues_by_theme=rejected_cues_by_theme,
    )


def split_positive_clauses(text: str) -> list[str]:
    """Return raw text of clauses classified as positive (non-negated, non-uncertain)."""
    return [c.text for c in parse_text_clauses(text) if c.polarity == "positive"]


def extract_positive_text_for_overlap(text: str) -> str:
    """Return positive non-conflicted clause text for conservative token overlap."""
    analysis = analyze_profile_language(explicit_interests=[], discovery_prompt=text)
    return analysis.positive_text_by_field["discoveryPrompt"]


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
    """Conservatively infer domain themes from natural-language fields."""
    analysis = analyze_profile_language(
        explicit_interests=explicit_interests,
        discovery_prompt=discovery_prompt,
        industries=industries,
        activities=activities,
        short_term_goals=short_term_goals,
        long_term_goals=long_term_goals,
        goal_other=goal_other,
    )
    return analysis.inferred_themes


def _public_theme_entry(entry: dict[str, Any]) -> dict[str, Any]:
    return {
        "theme": entry["theme"],
        "source": entry["source"],
        "matchedCues": list(entry.get("matchedCues") or []),
        "note": entry.get("note", ""),
    }


def format_rejected_theme_summary(
    theme: str,
    *,
    scope: Literal["field", "activity"] = "field",
    matched_cues: list[str] | tuple[str, ...] = (),
) -> dict[str, Any]:
    """Build a bounded public RejectedThemeSummary dict."""
    clean_theme = str(theme or "").strip()[:100]
    clean_scope: Literal["field", "activity"] = (
        "activity" if scope == "activity" else "field"
    )
    clean_cues: list[str] = []
    seen_cues: set[str] = set()
    for cue in matched_cues:
        cleaned = str(cue or "").strip()[:80]
        key = cleaned.casefold()
        if cleaned and key not in seen_cues and len(clean_cues) < 8:
            seen_cues.add(key)
            clean_cues.append(cleaned)

    cue_preview = ", ".join(f"'{c}'" for c in clean_cues[:3])
    if clean_scope == "activity":
        note = (
            f"Noted as an activity dislike ({cue_preview}); does not block the broader field."
            if cue_preview
            else "Noted as an activity dislike in your notes; does not block the broader field."
        )
    else:
        note = (
            f"Excluded from profile fit based on your notes ({cue_preview})."
            if cue_preview
            else "Excluded from profile fit based on your written notes."
        )

    return {
        "theme": clean_theme,
        "scope": clean_scope,
        "matchedCues": clean_cues,
        "note": note[:240],
    }


def _public_rejected_theme_entry(entry: dict[str, Any]) -> dict[str, Any] | None:
    theme = str(entry.get("theme") or "").strip()[:100]
    if not theme:
        return None
    scope: Literal["field", "activity"] = (
        "activity" if entry.get("scope") == "activity" else "field"
    )
    cues = list(entry.get("matchedCues") or [])
    raw_note = str(entry.get("note") or "").strip()
    if raw_note:
        clean_cues: list[str] = []
        seen_cues: set[str] = set()
        for cue in cues:
            cleaned = str(cue or "").strip()[:80]
            key = cleaned.casefold()
            if cleaned and key not in seen_cues and len(clean_cues) < 8:
                seen_cues.add(key)
                clean_cues.append(cleaned)
        return {
            "theme": theme,
            "scope": scope,
            "matchedCues": clean_cues,
            "note": raw_note[:240],
        }
    return format_rejected_theme_summary(theme, scope=scope, matched_cues=cues)


_VALID_CONFLICT_KINDS: frozenset[str] = frozenset(
    {
        "explicit_interest_vs_rejection",
        "written_goal_vs_rejection",
        "positive_vs_negative_notes",
        "reflection_vs_profile",
    }
)


def _public_conflict_entry(entry: dict[str, Any]) -> dict[str, Any] | None:
    conflict_id = str(entry.get("conflictId") or "").strip()[:80]
    kind = str(entry.get("kind") or "").strip()
    topic = str(entry.get("topic") or "").strip()[:100]
    summary = str(entry.get("summary") or "").strip()[:280]
    question = str(entry.get("clarificationQuestion") or "").strip()[:240]
    if (
        not conflict_id
        or kind not in _VALID_CONFLICT_KINDS
        or not topic
        or not summary
        or not question
    ):
        return None
    return {
        "conflictId": conflict_id,
        "kind": kind,
        "topic": topic,
        "summary": summary,
        "clarificationQuestion": question,
    }


def build_profile_insights(signals: dict[str, Any]) -> dict[str, Any]:
    """Build bounded, typed ProfileInsights separating explicit interests from NL inferences."""
    explicit_interests = list(signals.get("interests") or [])[:30]
    inferred_themes = [
        _public_theme_entry(entry) for entry in (signals.get("inferred_themes") or [])[:12]
    ]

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

    rejected_themes: list[dict[str, Any]] = []
    raw_rejected_entries = signals.get("rejected_theme_details")
    if isinstance(raw_rejected_entries, list):
        for entry in raw_rejected_entries:
            if not isinstance(entry, dict):
                continue
            public_entry = _public_rejected_theme_entry(entry)
            if public_entry is not None and len(rejected_themes) < 16:
                rejected_themes.append(public_entry)
    else:
        for theme_name in (signals.get("rejected_themes") or [])[:16]:
            cleaned_theme = str(theme_name or "").strip()
            if cleaned_theme:
                rejected_themes.append(
                    format_rejected_theme_summary(cleaned_theme, scope="field")
                )

    conflicts: list[dict[str, Any]] = []
    seen_conflict_keys: set[tuple[str, str]] = set()
    for entry in (signals.get("profile_conflicts") or []):
        if not isinstance(entry, dict):
            continue
        public_conflict = _public_conflict_entry(entry)
        if public_conflict is None:
            continue
        c_key = (public_conflict["kind"], public_conflict["topic"].casefold())
        if c_key in seen_conflict_keys or len(conflicts) >= 10:
            continue
        seen_conflict_keys.add(c_key)
        conflicts.append(public_conflict)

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
        "rejectedThemes": rejected_themes[:16],
        "conflicts": conflicts[:10],
        "activeConstraints": active_constraints[:8],
        "missingSignals": missing_signals[:8],
        "summaryNote": summary_note,
    }


def _select_free_note(adaptations: dict[str, str], equipment: str) -> str:
    """Select a hardware-consistent zero-cost note so budget advice never contradicts device access."""
    if equipment == "none" and "free_note_no_device" in adaptations:
        return adaptations["free_note_no_device"]
    if equipment == "phone" and "free_note_phone" in adaptations:
        return adaptations["free_note_phone"]
    if "free_note" in adaptations:
        return adaptations["free_note"]
    if equipment == "none":
        return "Keep the entire exercise zero-cost using paper notes and free public/school resources."
    return "Use only free tiers, open resources, or paper notes with zero upfront cost."


def build_adapted_experiment(item: dict[str, Any], signals: dict[str, Any]) -> str:
    """Return a concrete, direction-specific starter experiment feasible under all active constraints."""
    base_experiment = str(item.get("experiment") or "").strip()
    direction_id = str(item.get("id") or "").strip()
    equipment = str(signals.get("equipment") or "")
    budget = str(signals.get("budget") or "")
    hours = signals.get("weekly_hours")
    limitations = str(signals.get("limitations") or "").strip()

    adaptations = _DIRECTION_EXPERIMENT_ADAPTATIONS.get(direction_id, {})

    primary_axis: str | None = None
    chosen = base_experiment
    if equipment == "none" and "no_device" in adaptations:
        chosen = adaptations["no_device"]
        primary_axis = "device"
    elif equipment == "phone" and "phone" in adaptations:
        chosen = adaptations["phone"]
        primary_axis = "device"
    elif equipment == "limited" and "limited_internet" in adaptations:
        chosen = adaptations["limited_internet"]
        primary_axis = "device"
    elif isinstance(hours, int) and hours <= 3 and "tight_time" in adaptations:
        chosen = adaptations["tight_time"]
        primary_axis = "time"
    elif budget == "tight" and "tight_budget" in adaptations:
        chosen = adaptations["tight_budget"]
        primary_axis = "budget"
    elif not chosen:
        title = str(item.get("title") or "this direction").strip()
        skills = item.get("skills") or []
        lead_skill = str(skills[0]).strip() if skills else "a core foundational skill"
        chosen = (
            f"Run one small hands-on test in {title} focused on {lead_skill}, "
            "and write down two things that felt engaging vs. draining."
        )

    # Independently compose every remaining active constraint without duplicating
    # or contradicting guidance already stated in the chosen primary adaptation.
    supplements: list[str] = []

    if isinstance(hours, int) and hours <= 3 and primary_axis != "time":
        supplements.append(
            f"Break this into two short 25-minute blocks so it fits comfortably within your {hours} hr(s)/week schedule."
        )

    if budget == "tight" and primary_axis != "budget":
        if not _ALREADY_FREE_MENTION_RE.search(chosen):
            supplements.append(_select_free_note(adaptations, equipment))

    if limitations:
        preview = limitations if len(limitations) <= 80 else f"{limitations[:77].rstrip()}..."
        supplements.append(
            f"Schedule the session around your noted considerations ({preview})."
        )

    full_text = " ".join([chosen, *supplements]).strip()
    return full_text[:1000]


def build_rejected_contrast_experiment(
    item: dict[str, Any],
    signals: dict[str, Any],
    *,
    rejected_theme: str,
    has_conflict: bool = False,
    known_skills: list[str] | tuple[str, ...] = (),
) -> str:
    """Return a neutral reflection/contrast prompt for a direction blocked by primary-theme rejection.

    Never asks the student to perform the rejected activity; preserves transferable-skill
    awareness and remains zero-cost and device-independent.
    """
    title = str(item.get("title") or "this direction").strip()
    theme_label = str(rejected_theme or "this theme").strip()
    skills_preview = [str(s).strip() for s in known_skills if str(s).strip()][:2]
    limitations = str(signals.get("limitations") or "").strip()

    if has_conflict:
        parts = [
            f"Before trying any hands-on work in {title}, spend 10 minutes clarifying the conflicting "
            f"signals around {theme_label} in your profile: write down which specific part appeals "
            "to you versus what you want to avoid, then compare that against your non-rejected directions."
        ]
    else:
        parts = [
            f"Skip hands-on work in {title} for now since your notes explicitly rejected {theme_label}. "
            f"Instead, spend 10 minutes noting what specifically puts you off about {theme_label} "
            "(such as day-to-day tasks, tools, or pace) and compare that list against your higher-ranked "
            "non-rejected directions to sharpen what you want to avoid."
        ]

    if skills_preview:
        parts.append(
            f"Note how your transferable skills ({', '.join(skills_preview)}) could be reused in a "
            f"non-rejected direction without pursuing {theme_label}."
        )

    if limitations:
        preview = limitations if len(limitations) <= 80 else f"{limitations[:77].rstrip()}..."
        parts.append(
            f"Keep this reflection brief and zero-cost around your noted considerations ({preview})."
        )

    return " ".join(parts).strip()[:1000]
