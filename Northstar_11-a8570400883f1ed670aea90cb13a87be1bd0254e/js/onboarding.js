import {
  BUDGET_OPTIONS,
  EQUIPMENT_OPTIONS,
  ANSWER_DEFAULTS,
  ONBOARDING_VIEWS,
  clearProfileDraft,
  createEmptyDraft,
  readProfileDraft,
  saveProfileDraft,
} from './profile-storage.js';

const MAX_WEEKLY_HOURS = 80;
const DISCOVERY_PAGE = 'opportunities.html';

const form = document.querySelector('#onboarding-form');
const views = form.querySelectorAll('[data-view]');
const progressSection = document.querySelector('#progress-section');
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
const reviewList = document.querySelector('#review-list');
const restartButton = document.querySelector('#restart-button');

const draft = readProfileDraft() ?? createEmptyDraft();
const STEP_VIEWS = ONBOARDING_VIEWS.slice(0, 4);

function readAnswersFromForm() {
  const data = new FormData(form);
  return Object.fromEntries(
    Object.entries(ANSWER_DEFAULTS).map(([key, fallback]) => [
      key,
      Array.isArray(fallback) ? data.getAll(key) : (data.get(key) ?? ''),
    ])
  );
}

function persistAnswers() {
  draft.answers = readAnswersFromForm();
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

function restoreForm() {
  draft.customInterests.forEach((value) => {
    interestChips.append(createInterestChip(value, false));
  });

  form.querySelectorAll('input[name], textarea[name]').forEach((field) => {
    const saved = draft.answers[field.name];
    if (field.type === 'checkbox') {
      field.checked = saved.includes(field.value);
    } else if (field.type === 'radio') {
      field.checked = saved === field.value;
    } else {
      field.value = saved;
    }
  });
}

function addCustomInterest() {
  const value = customInterestInput.value.trim();
  if (!value) return;

  const existing = [...interestChips.querySelectorAll('input[name="interests"]')].find(
    (input) => input.value.toLowerCase() === value.toLowerCase()
  );

  if (existing) {
    existing.checked = true;
  } else {
    interestChips.append(createInterestChip(value, true));
    draft.customInterests.push(value);
  }

  customInterestInput.value = '';
  persistAnswers();
}

function findStepProblem() {
  const { answers } = draft;

  if (draft.view === 'step-1' && answers.interests.length === 0) {
    return {
      message: 'Choose at least one interest so Northstar knows where to start.',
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

  return [
    {
      view: 'step-1',
      title: 'Interests',
      rows: [
        ['Subjects and fields', a.interests],
        ['Industries to explore', a.industries],
        ['Activities you enjoy', a.activities],
      ],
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

  const text = Array.isArray(value) ? value.join(', ') : value.trim();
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
  progressText.textContent = draft.view === 'review' ? 'Final review' : `Step ${activeStep} of ${STEP_VIEWS.length}`;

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
  saveProfileDraft(draft);
  render();
  document.querySelector(`[data-view="${view}"] .view-title`).focus();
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
