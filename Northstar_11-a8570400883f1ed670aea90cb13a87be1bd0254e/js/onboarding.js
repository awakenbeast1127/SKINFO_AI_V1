import {
  ANSWER_DEFAULTS,
  BUDGET_OPTIONS,
  EQUIPMENT_OPTIONS,
  MAX_DISCOVERY_PROMPT_LENGTH,
  MAX_INTEREST_ITEMS,
  MAX_LIST_ITEM_LENGTH,
  ONBOARDING_VIEWS,
  STANDARD_INTERESTS,
  clearProfileDraft,
  createEmptyDraft,
  readProfileDraft,
  saveProfileDraft,
} from './profile-storage.js';

const MAX_WEEKLY_HOURS = 80;
const DISCOVERY_PAGE = 'opportunities.html';

const form = document.querySelector('#onboarding-form');
const views = form.querySelectorAll('[data-view]');
const progressBar = document.querySelector('#progress-bar');
const progressFill = document.querySelector('#progress-fill');
const progressText = document.querySelector('#progress-text');
const progressItems = document.querySelectorAll('.progress-steps li');
const formError = document.querySelector('#form-error');
const backButton = document.querySelector('#back-button');
const nextButton = document.querySelector('#next-button');
const interestChips = document.querySelector('#interest-chips');
const customInterestInput = document.querySelector('#custom-interest');
const addInterestButton = document.querySelector('#add-interest-button');
const customInterestFeedback = document.querySelector('#custom-interest-feedback');
const discoveryPromptField = document.querySelector('#discoveryPrompt');
const discoveryPromptCount = document.querySelector('#discovery-prompt-count');
const reviewList = document.querySelector('#review-list');
const restartButton = document.querySelector('#restart-button');

const STEP_VIEWS = ONBOARDING_VIEWS.slice(0, 4);

const staticInterestKeys = new Set(
  [...interestChips.querySelectorAll('input[name="interests"]')].map((input) =>
    input.value.trim().toLowerCase()
  )
);
const standardInterestKeys = new Set(
  STANDARD_INTERESTS.map((item) => item.trim().toLowerCase())
);

const draft = readProfileDraft() ?? createEmptyDraft();
draft.view = resolveInitialView(draft.view);

function resolveInitialView(savedView) {
  try {
    const params = new URLSearchParams(window.location.search);
    const requestedStep = params.get('step');
    if (requestedStep && ONBOARDING_VIEWS.includes(requestedStep)) {
      return requestedStep;
    }
  } catch {
    // Ignore malformed query string and fall back to saved view.
  }
  return ONBOARDING_VIEWS.includes(savedView) ? savedView : 'step-1';
}

function getFormFieldNames() {
  return new Set(
    [...form.querySelectorAll('input[name], textarea[name], select[name]')].map(
      (field) => field.name
    )
  );
}

function showCustomInterestFeedback(message) {
  if (!customInterestFeedback) return;
  if (!message) {
    customInterestFeedback.textContent = '';
    customInterestFeedback.hidden = true;
    return;
  }
  customInterestFeedback.textContent = message;
  customInterestFeedback.hidden = false;
}

function updateDiscoveryPromptCounter() {
  if (!discoveryPromptField || !discoveryPromptCount) return;
  const length = discoveryPromptField.value.length;
  discoveryPromptCount.textContent = `${length} / ${MAX_DISCOVERY_PROMPT_LENGTH}`;
  discoveryPromptCount.classList.toggle('is-near-limit', length >= 900);
}

function syncCustomInterestsFromChecked(checkedInterests) {
  const seen = new Set();
  const nextCustom = [];

  for (const item of checkedInterests) {
    const trimmed = item.trim().slice(0, MAX_LIST_ITEM_LENGTH);
    if (!trimmed) continue;
    const key = trimmed.toLowerCase();
    if (staticInterestKeys.has(key) || standardInterestKeys.has(key) || seen.has(key)) {
      continue;
    }
    seen.add(key);
    nextCustom.push(trimmed);
    if (nextCustom.length >= MAX_INTEREST_ITEMS) break;
  }

  return nextCustom;
}

function readAnswersFromForm() {
  const data = new FormData(form);
  const fieldNames = getFormFieldNames();
  const merged = {
    ...structuredClone(ANSWER_DEFAULTS),
    ...(draft.answers ?? {}),
  };

  Object.entries(ANSWER_DEFAULTS).forEach(([key, fallback]) => {
    if (!fieldNames.has(key)) return;

    if (Array.isArray(fallback)) {
      const seen = new Set();
      const values = [];
      for (const raw of data.getAll(key)) {
        if (typeof raw !== 'string') continue;
        const trimmed = raw.trim().slice(0, MAX_LIST_ITEM_LENGTH);
        if (!trimmed) continue;
        const normalizedKey = key === 'interests' ? trimmed.toLowerCase() : trimmed;
        if (seen.has(normalizedKey)) continue;
        seen.add(normalizedKey);
        values.push(trimmed);
        if (values.length >= MAX_INTEREST_ITEMS) break;
      }
      merged[key] = values;
    } else {
      const raw = data.get(key);
      let text = typeof raw === 'string' ? raw : '';
      if (key === 'discoveryPrompt' && text.length > MAX_DISCOVERY_PROMPT_LENGTH) {
        text = text.slice(0, MAX_DISCOVERY_PROMPT_LENGTH);
      }
      merged[key] = text;
    }
  });

  return merged;
}

function persistAnswers() {
  draft.answers = readAnswersFromForm();
  draft.customInterests = syncCustomInterestsFromChecked(draft.answers.interests);
  draft.revision = (Number.isInteger(draft.revision) && draft.revision >= 1 ? draft.revision : 1) + 1;
  draft.updatedAt = new Date().toISOString();
  updateDiscoveryPromptCounter();
  saveProfileDraft(draft);
}

function createInterestChip(value, checked) {
  const label = document.createElement('label');
  label.className = 'chip';

  const input = document.createElement('input');
  input.type = 'checkbox';
  input.name = 'interests';
  input.value = value;
  input.checked = checked;

  const text = document.createElement('span');
  text.textContent = value;

  label.append(input, text);
  return label;
}

function getCheckedInterestCount() {
  return interestChips.querySelectorAll('input[name="interests"]:checked').length;
}

function restoreForm() {
  const existingChipKeys = new Set(staticInterestKeys);
  const extraCandidates = [
    ...(Array.isArray(draft.customInterests) ? draft.customInterests : []),
    ...(Array.isArray(draft.answers?.interests) ? draft.answers.interests : []),
  ];

  for (const rawValue of extraCandidates) {
    if (typeof rawValue !== 'string') continue;
    const trimmed = rawValue.trim().slice(0, MAX_LIST_ITEM_LENGTH);
    if (!trimmed) continue;
    const key = trimmed.toLowerCase();
    if (existingChipKeys.has(key)) continue;
    existingChipKeys.add(key);
    interestChips.append(createInterestChip(trimmed, false));
  }

  form.querySelectorAll('input[name], textarea[name]').forEach((field) => {
    const saved = draft.answers[field.name];
    if (field.type === 'checkbox') {
      if (!Array.isArray(saved)) {
        field.checked = false;
      } else if (field.name === 'interests') {
        const targetKey = field.value.trim().toLowerCase();
        field.checked = saved.some(
          (item) => typeof item === 'string' && item.trim().toLowerCase() === targetKey
        );
      } else {
        field.checked = saved.includes(field.value);
      }
    } else if (field.type === 'radio') {
      field.checked = saved === field.value;
    } else {
      field.value = typeof saved === 'string' ? saved : '';
    }
  });

  updateDiscoveryPromptCounter();
}

function addCustomInterest() {
  const value = customInterestInput.value.trim();
  if (!value) {
    showCustomInterestFeedback('');
    return;
  }

  if (value.length > MAX_LIST_ITEM_LENGTH) {
    showCustomInterestFeedback(
      `Keep each interest to ${MAX_LIST_ITEM_LENGTH} characters or fewer.`
    );
    customInterestInput.focus();
    return;
  }

  const existing = [...interestChips.querySelectorAll('input[name="interests"]')].find(
    (input) => input.value.trim().toLowerCase() === value.toLowerCase()
  );

  if (existing) {
    if (!existing.checked) {
      if (getCheckedInterestCount() >= MAX_INTEREST_ITEMS) {
        showCustomInterestFeedback(
          `You can select up to ${MAX_INTEREST_ITEMS} interests.`
        );
        return;
      }
      existing.checked = true;
    }
  } else {
    if (getCheckedInterestCount() >= MAX_INTEREST_ITEMS) {
      showCustomInterestFeedback(
        `You can select up to ${MAX_INTEREST_ITEMS} interests.`
      );
      return;
    }
    interestChips.append(createInterestChip(value, true));
  }

  customInterestInput.value = '';
  showCustomInterestFeedback('');
  persistAnswers();
}

function findStepProblem() {
  const { answers } = draft;

  if (draft.view === 'step-1' && answers.interests.length === 0) {
    return {
      message: 'Choose at least one interest so Skinfo AI knows where to start.',
      field: interestChips.querySelector('input'),
    };
  }

  if (draft.view === 'step-3' && answers.goalTypes.length === 0 && answers.goalOther.trim() === '') {
    return {
      message: 'Select at least one goal, or describe your own in the "Something else" box.',
      field: form.querySelector('[name="goalTypes"]'),
    };
  }

  if (draft.view === 'step-4') {
    const hours = Number(answers.weeklyHours);
    if (!Number.isInteger(hours) || hours < 1 || hours > MAX_WEEKLY_HOURS) {
      return {
        message: `Enter how many hours per week you can spend, from 1 to ${MAX_WEEKLY_HOURS}.`,
        field: form.querySelector('[name="weeklyHours"]'),
      };
    }

    if (answers.equipment === '') {
      return {
        message: 'Tell us whether you have a computer with internet access.',
        field: form.querySelector('[name="equipment"]'),
      };
    }
  }

  return null;
}

function showError(message, field) {
  formError.textContent = message;
  formError.hidden = false;
  field?.focus();
}

function buildReviewSections() {
  const { answers: a } = draft;
  const goals = [...a.goalTypes, a.goalOther.trim()].filter(Boolean);
  const step1Rows = [
    ['Subjects and fields', a.interests],
    ['Industries to explore', a.industries],
    ['Activities you enjoy', a.activities],
  ];

  if (typeof a.discoveryPrompt === 'string' && a.discoveryPrompt.trim()) {
    step1Rows.push(['In your own words', a.discoveryPrompt]);
  }

  return [
    {
      view: 'step-1',
      title: 'Interests',
      rows: step1Rows,
    },
    {
      view: 'step-2',
      title: 'Skills and experience',
      rows: [
        ['Technical skills', a.technicalSkills],
        ['Non-technical skills', a.softSkills],
        ['Projects and experience', a.projects],
        ['Activities and achievements', a.achievements],
      ],
    },
    {
      view: 'step-3',
      title: 'Goals',
      rows: [
        ['What you want to achieve', goals],
        ['Short-term goals', a.shortTermGoals],
        ['Long-term goals', a.longTermGoals],
      ],
    },
    {
      view: 'step-4',
      title: 'Availability and resources',
      rows: [
        ['Hours per week', a.weeklyHours ? `${a.weeklyHours} hours` : ''],
        ['Computer and internet', EQUIPMENT_OPTIONS[a.equipment] ?? ''],
        ['Budget', BUDGET_OPTIONS[a.budget] ?? ''],
        ['Other considerations', a.limitations],
      ],
    },
  ];
}

function createReviewRow(label, value) {
  const row = document.createElement('div');
  row.className = 'review-row';

  const term = document.createElement('dt');
  term.textContent = label;

  const text = Array.isArray(value) ? value.join(', ') : String(value ?? '').trim();
  const detail = document.createElement('dd');
  detail.textContent = text || 'Not answered';
  detail.classList.toggle('is-empty', !text);

  row.append(term, detail);
  return row;
}

function createReviewGroup(section) {
  const group = document.createElement('section');
  group.className = 'review-group';

  const header = document.createElement('div');
  header.className = 'review-group-header';

  const title = document.createElement('h3');
  title.textContent = section.title;

  const editButton = document.createElement('button');
  editButton.type = 'button';
  editButton.className = 'btn btn-secondary btn-small';
  editButton.textContent = 'Edit';
  editButton.setAttribute('aria-label', `Edit ${section.title}`);
  editButton.addEventListener('click', () => goToView(section.view));

  const list = document.createElement('dl');
  list.className = 'review-list';
  list.append(...section.rows.map(([label, value]) => createReviewRow(label, value)));

  header.append(title, editButton);
  group.append(header, list);
  return group;
}

function renderReview() {
  reviewList.replaceChildren(...buildReviewSections().map(createReviewGroup));
}

function render() {
  const stepIndex = STEP_VIEWS.indexOf(draft.view);
  const completedSteps = stepIndex === -1 ? STEP_VIEWS.length : stepIndex;
  const activeStep = completedSteps + (stepIndex === -1 ? 0 : 1);
  const percent = (activeStep / STEP_VIEWS.length) * 100;

  views.forEach((view) => {
    view.hidden = view.dataset.view !== draft.view;
  });

  formError.hidden = true;
  progressFill.style.width = `${percent}%`;
  progressBar.setAttribute('aria-valuenow', String(percent));
  progressText.textContent =
    draft.view === 'review' ? 'Final review' : `Step ${activeStep} of ${STEP_VIEWS.length}`;

  progressItems.forEach((item, index) => {
    const isCurrent = index === stepIndex;
    item.classList.toggle('is-complete', index < completedSteps);
    item.classList.toggle('is-current', isCurrent);
    if (isCurrent) {
      item.setAttribute('aria-current', 'step');
    } else {
      item.removeAttribute('aria-current');
    }
  });

  backButton.hidden = draft.view === 'step-1';
  nextButton.textContent = draft.view === 'review' ? 'Discover My Opportunities' : 'Continue';

  if (draft.view === 'review') renderReview();
}

function goToView(view) {
  draft.view = view;
  draft.updatedAt = new Date().toISOString();
  saveProfileDraft(draft);
  render();
  document.querySelector(`[data-view="${view}"] .view-title`)?.focus();
}

function goNext() {
  if (draft.view === 'review') {
    persistAnswers();
    window.location.href = DISCOVERY_PAGE;
    return;
  }

  const problem = findStepProblem();
  if (problem) {
    showError(problem.message, problem.field);
    return;
  }

  goToView(ONBOARDING_VIEWS[ONBOARDING_VIEWS.indexOf(draft.view) + 1]);
}

function goBack() {
  goToView(ONBOARDING_VIEWS[ONBOARDING_VIEWS.indexOf(draft.view) - 1]);
}

function startOver() {
  if (!window.confirm('Start over? This clears the answers saved in this browser.')) return;
  clearProfileDraft();
  window.location.reload();
}

restoreForm();
render();

interestChips.addEventListener('change', (event) => {
  const input = event.target;
  if (!(input instanceof HTMLInputElement) || input.name !== 'interests') return;
  if (input.checked && getCheckedInterestCount() > MAX_INTEREST_ITEMS) {
    input.checked = false;
    showCustomInterestFeedback(`You can select up to ${MAX_INTEREST_ITEMS} interests.`);
    return;
  }
  showCustomInterestFeedback('');
});

form.addEventListener('input', persistAnswers);
form.addEventListener('change', persistAnswers);
form.addEventListener('submit', (event) => {
  event.preventDefault();
  goNext();
});

backButton.addEventListener('click', goBack);
addInterestButton.addEventListener('click', addCustomInterest);
customInterestInput.addEventListener('keydown', (event) => {
  if (event.key !== 'Enter') return;
  event.preventDefault();
  addCustomInterest();
});
restartButton.addEventListener('click', startOver);
