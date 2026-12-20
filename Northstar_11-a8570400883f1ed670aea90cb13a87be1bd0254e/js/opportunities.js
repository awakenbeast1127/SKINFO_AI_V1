import { BUDGET_OPTIONS, EQUIPMENT_OPTIONS, readProfileDraft } from './profile-storage.js';
import { DIRECTIONS_CATALOG } from './opportunity-data.js';
import {
  formatClusterLabel,
  formatScoreDimensionLine,
  getOriginLabel,
  isValidDirection,
  normalizeDiscoveryResponse,
  selectLocalFallbackDirections,
} from './recommendation-engine.js';
import { discoverDirections, getHealth } from './api.js';

const LEGACY_SELECTION_STORAGE_KEY = 'northstar.discovery.selection';
const SELECTION_STORAGE_KEY = 'skinfo.discovery.selection';
const DEFAULT_MAX_DIRECTIONS = 6;

const snapshotContainer = document.querySelector('#snapshot');
const serviceStatus = document.querySelector('#service-status');
const apiModeNotice = document.querySelector('#api-mode-notice');
const diversitySummaryElement = document.querySelector('#diversity-summary');
const selectionStatus = document.querySelector('#selection-status');
const opportunityList = document.querySelector('#opportunity-list');

const catalogDirections = DIRECTIONS_CATALOG.filter(isValidDirection);

function createElement(tag, className, text) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (text !== undefined) element.textContent = text;
  return element;
}

function createList(items, className) {
  const list = createElement('ul', className);
  list.append(...items.map((item) => createElement('li', '', item)));
  return list;
}

function createStateMessage(title, text, action) {
  const message = createElement('div', 'state-message');
  message.append(createElement('h3', '', title), createElement('p', '', text));
  if (action) message.append(action);
  return message;
}

function createOnboardingLink() {
  const link = createElement('a', 'btn btn-primary', 'Go to onboarding');
  link.href = 'onboarding.html';
  return link;
}

function labelled(label, value) {
  const text = typeof value === 'string' ? value.trim() : '';
  return text ? `${label}: ${text}` : '';
}

function buildSnapshotSections(answers) {
  return [
    {
      title: 'Interests',
      lines: [
        ...(Array.isArray(answers.interests) ? answers.interests : []),
        labelled('Industries', answers.industries ?? ''),
        labelled('Activities', answers.activities ?? ''),
      ],
    },
    {
      title: 'Existing skills',
      lines: [
        labelled('Technical', answers.technicalSkills ?? ''),
        labelled('Non-technical', answers.softSkills ?? ''),
        labelled('Experience', answers.projects ?? ''),
        labelled('Achievements', answers.achievements ?? ''),
      ],
    },
    {
      title: 'Goals',
      lines: [
        ...(Array.isArray(answers.goalTypes) ? answers.goalTypes : []),
        labelled('Something else', answers.goalOther ?? ''),
        labelled('Short term', answers.shortTermGoals ?? ''),
        labelled('Long term', answers.longTermGoals ?? ''),
      ],
    },
    {
      title: 'Weekly availability',
      lines: [
        answers.weeklyHours ? `${answers.weeklyHours} hours per week` : '',
        labelled('Computer and internet', EQUIPMENT_OPTIONS[answers.equipment] ?? ''),
        labelled('Budget', BUDGET_OPTIONS[answers.budget] ?? ''),
        labelled('Considerations', answers.limitations ?? ''),
      ],
    },
  ].map((section) => ({ ...section, lines: section.lines.filter(Boolean) }));
}

function createSnapshotCard({ title, lines }) {
  const card = createElement('article', 'snapshot-card');
  card.append(createElement('h3', '', title));

  if (lines.length === 0) {
    card.append(createElement('p', 'snapshot-empty', 'Not answered yet.'));
  } else {
    card.append(createList(lines, 'snapshot-list'));
  }

  return card;
}

function renderSnapshot(draft) {
  if (!draft) {
    snapshotContainer.replaceChildren(
      createStateMessage(
        'We could not find your profile',
        'Complete onboarding to save your interests, skills, goals and availability in this browser. If you already did, your saved answers could not be read, and completing onboarding again will replace them.',
        createOnboardingLink()
      )
    );
    return;
  }

  const sections = buildSnapshotSections(draft.answers);

  if (sections.every((section) => section.lines.length === 0)) {
    snapshotContainer.replaceChildren(
      createStateMessage(
        'Your profile is still empty',
        'Answer the onboarding questions to see a summary of your profile here.',
        createOnboardingLink()
      )
    );
    return;
  }

  snapshotContainer.replaceChildren(...sections.map(createSnapshotCard));
}

function getAvailableOpportunities() {
  return Array.isArray(rankedOpportunities) ? rankedOpportunities : [];
}

function getSafeStorage() {
  try {
    return globalThis.localStorage ?? null;
  } catch {
    return null;
  }
}

function readSelectionRecord(key) {
  try {
    const storage = getSafeStorage();
    if (!storage) return null;
    const saved = JSON.parse(storage.getItem(key));
    const id = saved?.opportunityId;
    return typeof id === 'string' && id.trim() ? id : null;
  } catch {
    return null;
  }
}

function readSelectedId() {
  const current = readSelectionRecord(SELECTION_STORAGE_KEY);
  const candidate = current ?? readSelectionRecord(LEGACY_SELECTION_STORAGE_KEY);
  if (!candidate) return null;

  const isKnown = getAvailableOpportunities().some((item) => item.id === candidate);
  if (!isKnown) return null;
  if (!current) writeSelectedId(candidate);
  return candidate;
}

function writeSelectedId(id) {
  try {
    const storage = getSafeStorage();
    if (!storage) return;
    if (id) {
      storage.setItem(SELECTION_STORAGE_KEY, JSON.stringify({ opportunityId: id }));
    } else {
      storage.removeItem(SELECTION_STORAGE_KEY);
      storage.removeItem(LEGACY_SELECTION_STORAGE_KEY);
    }
  } catch {
    // Ignored on purpose: the selection will not survive a refresh.
  }
}

let rankedOpportunities = [];
let activeMode = 'local-fallback';
let selectedId = null;

function createDetailBlock(title, content) {
  const block = createElement('section', 'detail-block');
  block.append(createElement('h4', '', title), content);
  return block;
}

function createOpportunityDetails(opportunity) {
  const details = createElement('details', 'card-details');
  details.append(createElement('summary', '', 'View details'));

  const body = createElement('div', 'details-body');
  body.append(
    createDetailBlock('Why it is worth exploring', createElement('p', '', opportunity.whyExplore))
  );

  if (typeof opportunity.learningPotential === 'string' && opportunity.learningPotential.trim()) {
    body.append(
      createDetailBlock('Learning potential', createElement('p', '', opportunity.learningPotential))
    );
  }

  if (
    typeof opportunity.practicalAccessibility === 'string' &&
    opportunity.practicalAccessibility.trim()
  ) {
    body.append(
      createDetailBlock(
        'Practical accessibility',
        createElement('p', '', opportunity.practicalAccessibility)
      )
    );
  }

  body.append(
    createDetailBlock('Relevant skills', createList(opportunity.skills, 'tag-list')),
    createDetailBlock('Potential careers or businesses', createList(opportunity.paths, 'plain-list')),
    createDetailBlock('Try this experiment', createElement('p', '', opportunity.experiment))
  );

  if (Array.isArray(opportunity.nextExplorationSteps) && opportunity.nextExplorationSteps.length > 0) {
    body.append(
      createDetailBlock(
        'First exploration steps',
        createList(opportunity.nextExplorationSteps, 'plain-list')
      )
    );
  }

  if (Array.isArray(opportunity.uncertainties) && opportunity.uncertainties.length > 0) {
    body.append(
      createDetailBlock(
        'Open questions & uncertainties',
        createList(opportunity.uncertainties, 'plain-list')
      )
    );
  }

  if (opportunity.analysis && typeof opportunity.analysis === 'object') {
    if (Array.isArray(opportunity.analysis.strengths) && opportunity.analysis.strengths.length > 0) {
      body.append(
        createDetailBlock(
          'Why this fits your profile',
          createList(opportunity.analysis.strengths, 'plain-list')
        )
      );
    }

    if (Array.isArray(opportunity.knownSkills) && opportunity.knownSkills.length > 0) {
      body.append(
        createDetailBlock(
          'Skills you already have',
          createList(opportunity.knownSkills, 'plain-list')
        )
      );
    }

    if (Array.isArray(opportunity.skillGaps) && opportunity.skillGaps.length > 0) {
      body.append(
        createDetailBlock(
          'Skills to develop',
          createList(opportunity.skillGaps, 'plain-list')
        )
      );
    }

    if (opportunity.scoreBreakdown && typeof opportunity.scoreBreakdown === 'object') {
      const profileFitLabels = [
        ['interestAlignment', 'Interest fit'],
        ['goalAlignment', 'Goal fit'],
        ['skillAlignment', 'Skill fit'],
      ];
      const feasibilityLabels = [
        ['resourceCompatibility', 'Resource fit'],
        ['timeFeasibility', 'Time feasibility'],
      ];
      const formatLines = (pairs) =>
        pairs
          .map(([key, label]) => formatScoreDimensionLine(label, opportunity.scoreBreakdown[key]))
          .filter(Boolean);

      const profileLines = formatLines(profileFitLabels);
      const feasibilityLines = formatLines(feasibilityLabels);
      if (profileLines.length > 0) {
        const container = createElement('div');
        if (
          typeof opportunity.scoringMeta?.explanation === 'string' &&
          opportunity.scoringMeta.explanation.trim()
        ) {
          container.append(createElement('p', '', opportunity.scoringMeta.explanation.trim()));
        }
        container.append(createList(profileLines, 'plain-list'));
        body.append(createDetailBlock('Profile fit breakdown', container));
      }
      if (feasibilityLines.length > 0) {
        body.append(createDetailBlock('Execution feasibility (separate)', createList(feasibilityLines, 'plain-list')));
      }
    }

    if (typeof opportunity.analysis.summary === 'string' && opportunity.analysis.summary.trim()) {
      body.append(
        createDetailBlock(
          'Skinfo AI assessment',
          createElement('p', '', opportunity.analysis.summary.trim())
        )
      );
    }
    if (Array.isArray(opportunity.analysis.nextSteps) && opportunity.analysis.nextSteps.length > 0) {
      body.append(createDetailBlock('Suggested next steps', createList(opportunity.analysis.nextSteps, 'plain-list')));
    }
    if (typeof opportunity.analysis.caveat === 'string' && opportunity.analysis.caveat.trim()) {
      body.append(
        createDetailBlock('Important context', createElement('p', '', opportunity.analysis.caveat.trim()))
      );
    }
  }

  details.append(body);
  return details;
}

function createOpportunityCard(opportunity) {
  const isSelected = opportunity.id === selectedId;
  const card = createElement('article', isSelected ? 'opportunity-card is-selected' : 'opportunity-card');

  const tags = createElement('div', 'card-tags');
  const clusterLabel = formatClusterLabel(opportunity.domainCluster);
  if (clusterLabel) {
    tags.append(createElement('span', 'cluster-tag', clusterLabel));
  }
  tags.append(createElement('span', 'sample-tag', getOriginLabel(opportunity.origin)));
  if (isSelected) tags.append(createElement('span', 'selected-badge', 'Selected'));
  if (Number.isFinite(opportunity.fitScore)) {
    tags.append(createElement('span', 'fit-score', `${opportunity.fitScore}% match`));
  }

  card.append(
    tags,
    createElement('h3', '', opportunity.title),
    createElement('p', 'card-description', opportunity.description)
  );

  if (typeof opportunity.selectionReason === 'string' && opportunity.selectionReason.trim()) {
    card.append(createElement('p', 'selection-reason', opportunity.selectionReason));
  }

  const matchedInterests = Array.isArray(opportunity.matchedInterests)
    ? opportunity.matchedInterests
    : [];
  const matchedGoals = Array.isArray(opportunity.matchedGoals) ? opportunity.matchedGoals : [];

  if (matchedInterests.length > 0) {
    card.append(
      createElement(
        'p',
        'interest-link',
        `Connects to your interests: ${matchedInterests.join(', ')}`
      )
    );
  }

  if (matchedGoals.length > 0) {
    card.append(
      createElement(
        'p',
        'interest-link',
        `Supports your goals: ${matchedGoals.join(', ')}`
      )
    );
  }

  const selectButton = createElement('button', 'btn btn-select', 'Explore this direction');
  selectButton.type = 'button';
  selectButton.setAttribute('aria-pressed', String(isSelected));
  selectButton.addEventListener('click', () => setSelectedId(isSelected ? null : opportunity.id));

  card.append(createOpportunityDetails(opportunity), selectButton);
  return card;
}

function renderSelectionStatus() {
  const selected = getAvailableOpportunities().find((item) => item.id === selectedId);

  if (!selected) {
    selectionStatus.replaceChildren(
      createElement('p', '', 'No direction selected yet. Choose one you would like to explore and it will be saved here.')
    );
    return;
  }

  const message = createElement('p');
  message.append('Your current direction: ', createElement('strong', '', selected.title));

  const clearButton = createElement('button', 'text-button', 'Clear selection');
  clearButton.type = 'button';
  clearButton.addEventListener('click', () => setSelectedId(null));

  selectionStatus.replaceChildren(message, clearButton);
}

function updateModeNotice(mode, disclaimer) {
  if (!apiModeNotice) return;

  const modeLabels = {
    'llm-assisted': 'Skinfo AI discovery — LLM-assisted analysis',
    'transparent-rules': 'Skinfo AI discovery — deterministic rules mode',
    'local-fallback': 'Local catalog preview — offline browser fallback',
  };

  const defaultDisclaimers = {
    'llm-assisted':
      'Directions are exploratory suggestions with LLM-assisted explanations, not guarantees. Market research and source verification are not included.',
    'transparent-rules':
      'Directions are exploratory options grounded in your profile and a curated baseline catalog — not career verdicts, proven skill assessments, or verified market forecasts.',
    'local-fallback':
      'Curated baseline directions are ranked in your browser because the backend API is unreachable.',
  };

  const title = modeLabels[mode] ?? modeLabels['local-fallback'];
  const cleanDisclaimer = typeof disclaimer === 'string' ? disclaimer.trim() : '';
  const bodyText = cleanDisclaimer || defaultDisclaimers[mode] || defaultDisclaimers['local-fallback'];

  apiModeNotice.classList.toggle('is-api-active', mode === 'llm-assisted' || mode === 'transparent-rules');
  apiModeNotice.replaceChildren(createElement('strong', '', title), document.createTextNode(bodyText));
}

function renderDiversitySummary(summary) {
  if (!diversitySummaryElement) return;
  const note = typeof summary?.note === 'string' ? summary.note.trim() : '';
  if (!note) {
    diversitySummaryElement.textContent = '';
    diversitySummaryElement.hidden = true;
    return;
  }
  diversitySummaryElement.textContent = note;
  diversitySummaryElement.hidden = false;
}

function renderServiceStatus({ ok, researchConfigured, mode }) {
  if (!serviceStatus) return;

  if (!ok) {
    serviceStatus.className = 'service-status is-offline';
    serviceStatus.textContent = 'Backend offline — using local catalog ranking';
    return;
  }

  const researchLabel = researchConfigured ? 'live research ready' : 'live research off';
  serviceStatus.className = 'service-status is-online';
  serviceStatus.textContent = `Backend connected (${mode}; ${researchLabel})`;
}

function renderOpportunityCards() {
  const currentList = getAvailableOpportunities();
  if (currentList.length === 0) {
    const isApiMode = activeMode === 'transparent-rules' || activeMode === 'llm-assisted';
    opportunityList.replaceChildren(
      isApiMode
        ? createStateMessage(
            'No directions returned',
            'The discovery service returned no directions for this profile right now. Try updating your onboarding answers or refreshing the page.',
            createOnboardingLink()
          )
        : createStateMessage(
            'Baseline directions are unavailable',
            'The curated directions catalog could not be loaded. Please refresh the page to try again.'
          )
    );
    return;
  }

  opportunityList.replaceChildren(
    ...currentList.map((opportunity) => createOpportunityCard(opportunity))
  );
}

function setSelectedId(id) {
  selectedId = id;
  writeSelectedId(id);
  renderSelectionStatus();
  renderOpportunityCards();
}

const draft = readProfileDraft();
const profileAnswers = draft?.answers ?? {};
const profileInterests = [
  ...(Array.isArray(profileAnswers.interests) ? profileAnswers.interests : []),
  ...(Array.isArray(draft?.customInterests) ? draft.customInterests : []),
];
const profileGoals = [
  ...(Array.isArray(profileAnswers.goalTypes) ? profileAnswers.goalTypes : []),
  ...(typeof profileAnswers.goalOther === 'string' && profileAnswers.goalOther.trim()
    ? [profileAnswers.goalOther.trim()]
    : []),
];

// Keep the local 12-direction catalog engine as a resilient fallback when the API is offline.
const localFallback = selectLocalFallbackDirections(
  catalogDirections,
  profileInterests,
  profileGoals,
  { maxDirections: DEFAULT_MAX_DIRECTIONS }
);
rankedOpportunities = localFallback.directions;
selectedId = readSelectedId();

renderSnapshot(draft);
renderDiversitySummary(localFallback.diversitySummary);
renderSelectionStatus();
renderOpportunityCards();

async function loadBackendHealth() {
  try {
    const status = await getHealth();
    renderServiceStatus({
      ok: status?.status === 'ok',
      researchConfigured: Boolean(status?.researchConfigured),
      mode: status?.mode ?? 'transparent-rules',
    });
  } catch (error) {
    console.warn('Skinfo AI health check failed; continuing independently.', error);
    renderServiceStatus({ ok: false });
  }
}

async function loadDiscoveryDirections() {
  try {
    const profile = {
      ...profileAnswers,
      customInterests: draft?.customInterests ?? [],
    };

    const result = await discoverDirections(profile, { maxDirections: DEFAULT_MAX_DIRECTIONS });
    const normalized = normalizeDiscoveryResponse(result);

    rankedOpportunities = normalized.directions;
    activeMode = normalized.mode ?? 'transparent-rules';
    selectedId = readSelectedId();
    updateModeNotice(activeMode, normalized.disclaimer);
    renderDiversitySummary(normalized.diversitySummary);
    renderSelectionStatus();
    renderOpportunityCards();
  } catch (error) {
    console.warn(
      'Skinfo AI discovery API unavailable; using local catalog fallback instead.',
      error
    );
    rankedOpportunities = localFallback.directions;
    activeMode = 'local-fallback';
    selectedId = readSelectedId();
    updateModeNotice('local-fallback');
    renderDiversitySummary(localFallback.diversitySummary);
    renderSelectionStatus();
    renderOpportunityCards();
  }
}

void Promise.allSettled([loadBackendHealth(), loadDiscoveryDirections()]);
