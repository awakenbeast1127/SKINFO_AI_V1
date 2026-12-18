import { BUDGET_OPTIONS, EQUIPMENT_OPTIONS, readProfileDraft } from './profile-storage.js';
import { SAMPLE_OPPORTUNITIES } from './opportunity-data.js';
import { rankOpportunities } from './recommendation-engine.js';


const SELECTION_STORAGE_KEY = 'northstar.discovery.selection';
const TEXT_FIELDS = ['id', 'title', 'description', 'whyExplore', 'experiment'];
const LIST_FIELDS = ['skills', 'paths', 'interestTags'];

const snapshotContainer = document.querySelector('#snapshot');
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

function readSelectedId() {
  try {
    const saved = JSON.parse(localStorage.getItem(SELECTION_STORAGE_KEY));
    const id = saved?.opportunityId;
    return opportunities.some((item) => item.id === id) ? id : null;
  } catch {
    return null;
  }
}

function writeSelectedId(id) {
  try {
    if (id) {
      localStorage.setItem(SELECTION_STORAGE_KEY, JSON.stringify({ opportunityId: id }));
    } else {
      localStorage.removeItem(SELECTION_STORAGE_KEY);
    }
  } catch {
    // Ignored on purpose: the selection will not survive a refresh.
  }
}

let selectedId = readSelectedId();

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

  card.append(tags, createElement('h3', '', opportunity.title), createElement('p', 'card-description', opportunity.description));

 // Display matching interests.
if (opportunity.matchedInterests.length > 0) {
  card.append(
    createElement(
      'p',
      'interest-link',
      `Connects to your interests: ${opportunity.matchedInterests.join(', ')}`
    )
  );
}

// Display matching goals.
if (opportunity.matchedGoals.length > 0) {
  card.append(
    createElement(
      'p',
      'interest-link',
      `Supports your goals: ${opportunity.matchedGoals.join(', ')}`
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
  const selected = opportunities.find((item) => item.id === selectedId);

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

function renderOpportunityCards(profileInterests) {
  if (opportunities.length === 0) {
    opportunityList.replaceChildren(
      createStateMessage(
        'Sample directions are unavailable',
        'The sample opportunities could not be loaded. Please refresh the page to try again.'
      )
    )
    return;
  }

  opportunityList.replaceChildren(
    ...rankedOpportunities.map((opportunity) => createOpportunityCard(opportunity, profileInterests))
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
const profileGoals = profileAnswers.goalTypes ?? [];

// Keep the existing local engine as a resilient fallback when the API is offline.
let rankedOpportunities = rankOpportunities(opportunities, profileInterests, profileGoals);

renderSnapshot(draft);
renderSelectionStatus();
renderOpportunityCards(profileInterests);

async function loadAiRecommendations() {
  if (!draft || opportunities.length === 0) return;

  try {
    const apiBaseUrl = import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000';
    const response = await fetch(`${apiBaseUrl}/api/v1/recommendations`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ profile: profileAnswers, opportunities }),
    });

    if (!response.ok) {
      throw new Error(`Recommendation API returned ${response.status}`);
    }

    const result = await response.json();
    if (!Array.isArray(result.recommendations)) {
      throw new Error('Recommendation API returned an invalid response');
    }

    rankedOpportunities = result.recommendations;
    renderOpportunityCards(profileInterests);
  } catch (error) {
    console.warn('Skinfo AI API unavailable; using local recommendations instead.', error);
  }
}

loadAiRecommendations();
