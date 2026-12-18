import { BUDGET_OPTIONS, EQUIPMENT_OPTIONS, readProfileDraft } from './profile-storage.js';
import { SAMPLE_OPPORTUNITIES } from './opportunity-data.js';
import { rankOpportunities } from './recommendation-engine.js';
import { getHealth, getRecommendations } from './api.js';

const LEGACY_SELECTION_STORAGE_KEY = 'northstar.discovery.selection';
const SELECTION_STORAGE_KEY = 'skinfo.discovery.selection';
const TEXT_FIELDS = ['id', 'title', 'description', 'whyExplore', 'experiment'];
const LIST_FIELDS = ['skills', 'paths', 'interestTags'];

const snapshotContainer = document.querySelector('#snapshot');
const serviceStatus = document.querySelector('#service-status');
const apiModeNotice = document.querySelector('#api-mode-notice');
const selectionStatus = document.querySelector('#selection-status');
const opportunityList = document.querySelector('#opportunity-list');

function isValidOpportunity(item) {
  return (
    TEXT_FIELDS.every((field) => typeof item?.[field] === 'string' && item[field].trim() !== '') &&
    LIST_FIELDS.every((field) => Array.isArray(item[field]))
  );
}

const opportunities = SAMPLE_OPPORTUNITIES.filter(isValidOpportunity);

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
  const text = value.trim();
  return text ? `${label}: ${text}` : '';
}

function buildSnapshotSections(answers) {
  return [
    {
      title: 'Interests',
      lines: answers.interests,
    },
    {
      title: 'Existing skills',
      lines: [
        labelled('Technical', answers.technicalSkills),
        labelled('Non-technical', answers.softSkills),
        labelled('Experience', answers.projects),
      ],
    },
    {
      title: 'Goals',
      lines: [
        ...answers.goalTypes,
        labelled('Something else', answers.goalOther),
        labelled('Short term', answers.shortTermGoals),
        labelled('Long term', answers.longTermGoals),
      ],
    },
    {
      title: 'Weekly availability',
      lines: [
        answers.weeklyHours ? `${answers.weeklyHours} hours per week` : '',
        labelled('Computer and internet', EQUIPMENT_OPTIONS[answers.equipment] ?? ''),
        labelled('Budget', BUDGET_OPTIONS[answers.budget] ?? ''),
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
  return Array.isArray(rankedOpportunities) && rankedOpportunities.length > 0
    ? rankedOpportunities
    : opportunities;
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
    createDetailBlock('Why it is worth exploring', createElement('p', '', opportunity.whyExplore)),
    createDetailBlock('Relevant skills', createList(opportunity.skills, 'tag-list')),
    createDetailBlock('Potential careers or businesses', createList(opportunity.paths, 'plain-list')),
    createDetailBlock('Try this experiment', createElement('p', '', opportunity.experiment))
  );

  if (opportunity.analysis) {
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
          .map(([key, label]) => {
            const dim = opportunity.scoreBreakdown[key];
            if (!dim || typeof dim !== 'object') return null;
            const ratio = dim.max > 0 ? `${dim.score}/${dim.max}` : 'not scored';
            return `${label}: ${ratio} — ${dim.detail}`;
          })
          .filter(Boolean);

      const profileLines = formatLines(profileFitLabels);
      const feasibilityLines = formatLines(feasibilityLabels);
      if (profileLines.length > 0) {
        const container = createElement('div');
        if (opportunity.scoringMeta?.explanation) {
          container.append(createElement('p', '', opportunity.scoringMeta.explanation));
        }
        container.append(createList(profileLines, 'plain-list'));
        body.append(createDetailBlock('Profile fit breakdown', container));
      }
      if (feasibilityLines.length > 0) {
        body.append(createDetailBlock('Execution feasibility (separate)', createList(feasibilityLines, 'plain-list')));
      }
    }

    body.append(
      createDetailBlock('Skinfo AI assessment', createElement('p', '', opportunity.analysis.summary))
    );
    if (Array.isArray(opportunity.analysis.nextSteps) && opportunity.analysis.nextSteps.length > 0) {
      body.append(createDetailBlock('Suggested next steps', createList(opportunity.analysis.nextSteps, 'plain-list')));
    }
    if (opportunity.analysis.caveat) {
      body.append(createDetailBlock('Important context', createElement('p', '', opportunity.analysis.caveat)));
    }
  }

  details.append(body);
  return details;
}

function createOpportunityCard(opportunity, profileInterests) {
  const isSelected = opportunity.id === selectedId;
  const card = createElement('article', isSelected ? 'opportunity-card is-selected' : 'opportunity-card');

  const tags = createElement('div', 'card-tags');
  tags.append(createElement('span', 'sample-tag', 'Sample direction'));
  if (isSelected) tags.append(createElement('span', 'selected-badge', 'Selected'));
  if (Number.isFinite(opportunity.fitScore)) {
  tags.append(
    createElement('span', 'fit-score', `${opportunity.fitScore}% match`)
  );
}

  card.append(tags, createElement('h3', '', opportunity.title), createElement('p', 'card-description', opportunity.description));


const matchedInterests = opportunity.matchedInterests ?? [];
const matchedGoals = opportunity.matchedGoals ?? [];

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
    'llm-assisted': 'Skinfo AI recommendations — LLM-assisted analysis',
    'transparent-rules': 'Skinfo AI recommendations — deterministic rules mode',
    'local-fallback': 'Sample directions — offline browser fallback',
  };

  const defaultDisclaimers = {
    'llm-assisted':
      'Recommendations are exploratory suggestions with LLM-assisted explanations, not guarantees. Market research and source verification are not included.',
    'transparent-rules':
      'Recommendations are exploratory suggestions ranked using transparent deterministic rules. Market research and source verification are not included.',
    'local-fallback':
      'Recommendations are exploratory suggestions ranked in your browser because the backend API is unreachable.',
  };

  const title = modeLabels[mode] ?? modeLabels['local-fallback'];
  const cleanDisclaimer = typeof disclaimer === 'string' ? disclaimer.trim() : '';
  const bodyText = cleanDisclaimer || defaultDisclaimers[mode] || defaultDisclaimers['local-fallback'];

  apiModeNotice.classList.toggle('is-api-active', mode === 'llm-assisted' || mode === 'transparent-rules');
  apiModeNotice.replaceChildren(createElement('strong', '', title), document.createTextNode(bodyText));
}

function renderServiceStatus({ ok, researchConfigured, mode }) {
  if (!serviceStatus) return;

  if (!ok) {
    serviceStatus.className = 'service-status is-offline';
    serviceStatus.textContent = 'Backend offline — using local browser ranking';
    return;
  }

  const researchLabel = researchConfigured ? 'live research ready' : 'live research off';
  serviceStatus.className = 'service-status is-online';
  serviceStatus.textContent = `Backend connected (${mode}; ${researchLabel})`;
}

function renderOpportunityCards(profileInterests) {
  const currentList = getAvailableOpportunities();
  if (currentList.length === 0) {
    opportunityList.replaceChildren(
      createStateMessage(
        'Sample directions are unavailable',
        'The sample opportunities could not be loaded. Please refresh the page to try again.'
      )
    );
    return;
  }

  opportunityList.replaceChildren(
    ...currentList.map((opportunity) => createOpportunityCard(opportunity, profileInterests))
  );
}

function setSelectedId(id) {
  selectedId = id;
  writeSelectedId(id);
  renderSelectionStatus();
  renderOpportunityCards(profileInterests);
}

const draft = readProfileDraft();
const profileAnswers = draft?.answers ?? {};
const profileInterests = profileAnswers.interests ?? [];
const profileGoals = [
  ...(Array.isArray(profileAnswers.goalTypes) ? profileAnswers.goalTypes : []),
  ...(typeof profileAnswers.goalOther === 'string' && profileAnswers.goalOther.trim()
    ? [profileAnswers.goalOther.trim()]
    : []),
];

// Keep the existing local engine as a resilient fallback when the API is offline.
rankedOpportunities = rankOpportunities(opportunities, profileInterests, profileGoals);
selectedId = readSelectedId();

renderSnapshot(draft);
renderSelectionStatus();
renderOpportunityCards(profileInterests);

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

async function loadAiRecommendations() {
  try {
    const profile = {
      ...profileAnswers,
      customInterests: draft?.customInterests ?? [],
    };

    const result = await getRecommendations(profile, opportunities);

    if (!Array.isArray(result.recommendations)) {
      throw new Error('Recommendation API returned an invalid response');
    }

    rankedOpportunities = result.recommendations;
    selectedId = readSelectedId();
    updateModeNotice(result.mode, result.disclaimer);
    renderSelectionStatus();
    renderOpportunityCards(profileInterests);
  } catch (error) {
    console.warn(
      'Skinfo AI API unavailable; using local recommendations instead.',
      error
    );
    updateModeNotice('local-fallback');
  }
}

void Promise.allSettled([loadBackendHealth(), loadAiRecommendations()]);
