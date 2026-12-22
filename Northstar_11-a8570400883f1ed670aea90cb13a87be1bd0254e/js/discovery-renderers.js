import { BUDGET_OPTIONS, EQUIPMENT_OPTIONS } from './profile-storage.js';
import {
  formatClusterLabel,
  formatScoreDimensionLine,
  getFeasibilitySummary,
  getModeMetadata,
  getOriginLabel,
  isRejectedContrastDirection,
  isSupportedOnlineMode,
  resolveDirectionExperiment,
  resolveDirectionNextSteps,
} from './recommendation-engine.js';

export const STARTER_PROMPTS = [
  'I enjoy biology and visual storytelling, not coding',
  'I have 4 hours/week on a phone and want to learn practical skills',
  'I like psychology, writing, and understanding how people make decisions',
  'I want to build a small student project or business with zero budget',
];

const MISSING_SIGNAL_STEP_MAP = new Map([
  ['interests', 'step-1'],
  ['skills', 'step-2'],
  ['goals', 'step-3'],
  ['weeklyHours', 'step-4'],
  ['equipment', 'step-4'],
  ['budget', 'step-4'],
]);

const ALLOWED_CONSTRAINT_LEVELS = new Set(['tight', 'constrained', 'adaptable', 'noted']);
const ALLOWED_FEASIBILITY_TIERS = new Set(['fits', 'workarounds', 'unscored']);
const ALLOWED_ERROR_KINDS = new Set(['rate-limit', 'validation', 'offline', 'error']);

const SELECT_BUTTON_IDLE_TEXT = 'Explore this direction';
const SELECT_BUTTON_ACTIVE_TEXT = 'Selected — click to clear';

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

function createStateMessage(title, text, actions = []) {
  const message = createElement('div', 'state-message');
  message.append(createElement('h3', '', title), createElement('p', '', text));
  const actionList = Array.isArray(actions) ? actions.filter(Boolean) : [actions].filter(Boolean);
  if (actionList.length > 0) {
    const row = createElement('div', 'state-message-actions');
    row.append(...actionList);
    message.append(row);
  }
  return message;
}

function createOnboardingLink(label = 'Go to onboarding', step = '') {
  const link = createElement('a', 'btn btn-primary', label);
  link.href = step ? `onboarding.html?step=${encodeURIComponent(step)}` : 'onboarding.html';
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
        labelled('Exploration note', answers.discoveryPrompt ?? ''),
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
        labelled(
          'Computer and internet',
          Object.hasOwn(EQUIPMENT_OPTIONS, answers.equipment)
            ? EQUIPMENT_OPTIONS[answers.equipment]
            : ''
        ),
        labelled(
          'Budget',
          Object.hasOwn(BUDGET_OPTIONS, answers.budget) ? BUDGET_OPTIONS[answers.budget] : ''
        ),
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

export function renderStarterPrompts(container, { onSelect } = {}) {
  if (!container) return;
  const buttons = STARTER_PROMPTS.map((prompt) => {
    const button = createElement('button', 'starter-chip', prompt);
    button.type = 'button';
    button.addEventListener('click', () => onSelect?.(prompt));
    return button;
  });
  container.replaceChildren(...buttons);
}

export function renderSnapshotSection(
  container,
  draft,
  { isQuickEntry = false, onFocusPrompt } = {}
) {
  if (!container) return;

  const sections = draft ? buildSnapshotSections(draft.answers ?? {}) : [];
  const hasAnySignal = sections.some((section) => section.lines.length > 0);

  if (!draft || !hasAnySignal) {
    const actions = [];
    if (onFocusPrompt) {
      const promptButton = createElement('button', 'btn btn-primary', 'Write a short prompt');
      promptButton.type = 'button';
      promptButton.addEventListener('click', () => onFocusPrompt());
      actions.push(promptButton);
      const onboardLink = createElement('a', 'btn btn-secondary', 'Complete 4-step onboarding');
      onboardLink.href = 'onboarding.html';
      actions.push(onboardLink);
    } else {
      actions.push(createOnboardingLink());
    }

    const title = isQuickEntry
      ? 'Baseline preview — 0% personal fit yet'
      : 'Your profile is still empty';
    const copy = isQuickEntry
      ? 'You are exploring without a saved profile yet. Type a sentence above to see personalized directions right away, or complete the 4-step onboarding anytime.'
      : 'Share a sentence in the prompt box above or complete onboarding to save your interests, skills, goals, and availability in this browser.';

    container.replaceChildren(createStateMessage(title, copy, actions));
    return;
  }

  container.replaceChildren(...sections.map(createSnapshotCard));
}

function createInsightSection(title, badgeText, badgeClass, contentNodes) {
  const section = createElement('section', 'insight-group');
  const header = createElement('div', 'insight-group-header');
  header.append(createElement('h3', '', title));
  if (badgeText) {
    header.append(createElement('span', `insight-kind-label ${badgeClass}`, badgeText));
  }
  section.append(header);
  if (Array.isArray(contentNodes)) {
    section.append(...contentNodes);
  } else if (contentNodes) {
    section.append(contentNodes);
  }
  return section;
}

export function renderProfileInsightsPanel(
  container,
  badgeElement,
  insights,
  { mode = 'local-fallback', explicitInterests = [], handlers = {} } = {}
) {
  if (!container) return;

  const isOnline = isSupportedOnlineMode(mode);
  if (badgeElement) {
    badgeElement.textContent = isOnline
      ? mode === 'hybrid'
        ? 'Validated hybrid analysis'
        : 'Live transparent rules'
      : 'Offline browser summary';
    badgeElement.className = `insights-mode-badge ${isOnline ? 'is-online' : 'is-offline'}`;
  }

  if (!insights || typeof insights !== 'object') {
    container.replaceChildren(
      createElement('p', 'insights-placeholder', 'Analyzing your profile signals…')
    );
    return;
  }

  const fragments = [];

  if (typeof insights.summaryNote === 'string' && insights.summaryNote.trim()) {
    fragments.push(createElement('p', 'insights-summary-note', insights.summaryNote.trim()));
  }

  const conflicts = Array.isArray(insights.conflicts) ? insights.conflicts : [];
  if (conflicts.length > 0) {
    const explicitSet = new Set(
      (Array.isArray(explicitInterests) ? explicitInterests : [])
        .map((item) => String(item ?? '').trim().toLowerCase())
        .filter(Boolean)
    );

    const conflictCards = conflicts.map((conflict) => {
      const card = createElement('article', 'insight-conflict-card');
      const header = createElement('div', 'conflict-card-header');
      header.append(
        createElement('span', 'conflict-pill', 'Conflict to clarify'),
        createElement('strong', 'conflict-topic', conflict.topic || 'Profile conflict')
      );
      card.append(header);

      if (conflict.summary) {
        card.append(createElement('p', 'conflict-summary', conflict.summary));
      }
      if (conflict.clarificationQuestion) {
        card.append(createElement('p', 'conflict-question', conflict.clarificationQuestion));
      }

      const actions = createElement('div', 'conflict-actions');
      const topicLower = String(conflict.topic ?? '').trim().toLowerCase();

      if (
        conflict.kind === 'explicit_interest_vs_rejection' &&
        topicLower &&
        explicitSet.has(topicLower) &&
        handlers.onRemoveInterest
      ) {
        const removeBtn = createElement(
          'button',
          'btn btn-secondary btn-small',
          `Remove "${conflict.topic}" interest`
        );
        removeBtn.type = 'button';
        removeBtn.addEventListener('click', () => handlers.onRemoveInterest(conflict.topic));
        actions.append(removeBtn);
      }

      if (conflict.kind === 'written_goal_vs_rejection') {
        const goalsLink = createElement('a', 'btn btn-secondary btn-small', 'Edit goals in onboarding');
        goalsLink.href = 'onboarding.html?step=step-3';
        actions.append(goalsLink);
      }

      if (handlers.onFocusPrompt) {
        const editPromptBtn = createElement('button', 'btn btn-secondary btn-small', 'Edit my prompt');
        editPromptBtn.type = 'button';
        editPromptBtn.addEventListener('click', () => handlers.onFocusPrompt());
        actions.append(editPromptBtn);
      }

      if (actions.childElementCount > 0) {
        card.append(actions);
      }
      return card;
    });

    const conflictWrap = createElement('div', 'conflict-card-list');
    conflictWrap.append(...conflictCards);
    fragments.push(
      createInsightSection(
        'Conflicts to clarify',
        'Action optional',
        'is-conflict',
        conflictWrap
      )
    );
  }

  const grid = createElement('div', 'insights-grid');

  // 1. Confirmed explicit interests
  const confirmed = Array.isArray(insights.explicitInterests) ? insights.explicitInterests : [];
  if (confirmed.length > 0) {
    const chipList = createElement('ul', 'insight-chip-list');
    confirmed.forEach((interest) => {
      const li = createElement('li', 'insight-chip is-confirmed');
      li.append(createElement('span', 'chip-text', interest));
      if (handlers.onRemoveInterest) {
        const removeBtn = createElement('button', 'chip-action-remove', '×');
        removeBtn.type = 'button';
        removeBtn.setAttribute('aria-label', `Remove ${interest} from confirmed interests`);
        removeBtn.addEventListener('click', () => handlers.onRemoveInterest(interest));
        li.append(removeBtn);
      }
      chipList.append(li);
    });
    grid.append(
      createInsightSection('Your selected interests', 'Confirmed', 'is-confirmed', chipList)
    );
  } else {
    const emptyText = createElement(
      'p',
      'insight-empty',
      'No interest chips selected yet. Pick interests in onboarding or confirm an inferred theme.'
    );
    grid.append(
      createInsightSection('Your selected interests', 'Confirmed', 'is-confirmed', emptyText)
    );
  }

  // 2. Tentative inferred themes
  const inferred = Array.isArray(insights.inferredThemes) ? insights.inferredThemes : [];
  if (inferred.length > 0) {
    const list = createElement('ul', 'insight-inferred-list');
    inferred.forEach((entry) => {
      const item = createElement('li', 'insight-inferred-item');
      const topRow = createElement('div', 'inferred-item-top');
      topRow.append(createElement('span', 'insight-chip is-inferred', entry.theme));
      if (Array.isArray(entry.matchedCues) && entry.matchedCues.length > 0) {
        topRow.append(
          createElement('span', 'inferred-cues', `Cues: ${entry.matchedCues.join(', ')}`)
        );
      }
      item.append(topRow);

      if (entry.note) {
        item.append(createElement('p', 'inferred-note', entry.note));
      }

      const actions = createElement('div', 'inferred-actions');
      if (handlers.onConfirmInferred) {
        const confirmBtn = createElement('button', 'btn btn-secondary btn-small', 'Confirm as interest');
        confirmBtn.type = 'button';
        confirmBtn.setAttribute('aria-label', `Confirm ${entry.theme} as a selected interest`);
        confirmBtn.addEventListener('click', () => handlers.onConfirmInferred(entry.theme));
        actions.append(confirmBtn);
      }
      if (handlers.onRejectInferred) {
        const rejectBtn = createElement('button', 'text-button insight-reject-btn', 'Not interested');
        rejectBtn.type = 'button';
        rejectBtn.setAttribute('aria-label', `Mark ${entry.theme} as not interested`);
        rejectBtn.addEventListener('click', () => handlers.onRejectInferred(entry.theme));
        actions.append(rejectBtn);
      }
      if (actions.childElementCount > 0) item.append(actions);
      list.append(item);
    });
    grid.append(
      createInsightSection('Themes noticed in your words', 'Inferred (tentative)', 'is-inferred', list)
    );
  } else {
    const emptyInferred = createElement(
      'p',
      'insight-empty',
      isOnline
        ? 'No additional themes were inferred from your written notes.'
        : 'Natural-language theme inference is available when the backend is connected.'
    );
    grid.append(
      createInsightSection(
        'Themes noticed in your words',
        'Inferred (tentative)',
        'is-inferred',
        emptyInferred
      )
    );
  }

  // 3. Excluded / rejected topics
  const rejected = Array.isArray(insights.rejectedThemes) ? insights.rejectedThemes : [];
  if (rejected.length > 0) {
    const rejectedList = createElement('ul', 'insight-rejected-list');
    rejected.forEach((entry) => {
      const li = createElement('li', 'insight-rejected-item');
      const row = createElement('div', 'rejected-item-top');
      const scopeTag = entry.scope === 'activity' ? 'Activity preference' : 'Excluded from fit';
      row.append(
        createElement('span', 'insight-chip is-rejected', entry.theme),
        createElement('span', 'rejected-scope-tag', scopeTag)
      );
      li.append(row);

      if (Array.isArray(entry.matchedCues) && entry.matchedCues.length > 0) {
        li.append(
          createElement('p', 'inferred-cues', `Noted from: ${entry.matchedCues.join(', ')}`)
        );
      }
      if (entry.note) {
        li.append(createElement('p', 'inferred-note', entry.note));
      }
      if (handlers.onFocusPrompt) {
        const editBtn = createElement('button', 'text-button insight-reject-btn', 'Edit wording');
        editBtn.type = 'button';
        editBtn.addEventListener('click', () => handlers.onFocusPrompt());
        li.append(editBtn);
      }
      rejectedList.append(li);
    });
    grid.append(
      createInsightSection('Excluded / rejected topics', 'Excluded', 'is-rejected', rejectedList)
    );
  }

  // 4. Practical setup constraints
  const constraints = Array.isArray(insights.activeConstraints) ? insights.activeConstraints : [];
  const constraintNodes = [];
  if (constraints.length > 0) {
    const list = createElement('ul', 'constraint-pill-list');
    constraints.forEach((item) => {
      const level = ALLOWED_CONSTRAINT_LEVELS.has(item.level) ? item.level : 'noted';
      const li = createElement('li', `constraint-pill is-${level}`);
      const top = createElement('div', 'constraint-pill-top');
      top.append(
        createElement('strong', '', item.label),
        createElement('span', 'constraint-level', level)
      );
      li.append(top);
      if (item.detail) {
        li.append(createElement('p', 'constraint-detail', item.detail));
      }
      list.append(li);
    });
    constraintNodes.push(list);
  } else {
    constraintNodes.push(
      createElement(
        'p',
        'insight-empty',
        'No weekly time, device, or budget setup shared yet.'
      )
    );
  }
  const setupLink = createElement('a', 'insight-step-link', 'Update availability & resources');
  setupLink.href = 'onboarding.html?step=step-4';
  constraintNodes.push(setupLink);
  grid.append(
    createInsightSection('Your practical setup', 'Separate from fit', 'is-setup', constraintNodes)
  );

  fragments.push(grid);

  // 5. Missing signals (collapsible)
  const missingSignals = Array.isArray(insights.missingSignals) ? insights.missingSignals : [];
  if (missingSignals.length > 0) {
    const details = createElement('details', 'missing-signals-details');
    details.append(
      createElement('summary', '', `Helpful details still missing (${missingSignals.length})`)
    );
    const list = createElement('ul', 'missing-signals-list');
    missingSignals.forEach((signal) => {
      const li = createElement('li', 'missing-signal-item');
      const copyWrap = createElement('div', 'missing-signal-copy');
      copyWrap.append(
        createElement('strong', '', signal.label),
        createElement('span', '', signal.detail)
      );
      const step = MISSING_SIGNAL_STEP_MAP.get(signal.field) ?? 'step-1';
      const link = createElement('a', 'insight-step-link', 'Add in onboarding');
      link.href = `onboarding.html?step=${encodeURIComponent(step)}`;
      li.append(copyWrap, link);
      list.append(li);
    });
    details.append(list);
    fragments.push(details);
  }

  container.replaceChildren(...fragments);
}

export function renderExplorerControls(
  container,
  state,
  { onLimitChange, onFilterChange, onSortChange, onResetFilters } = {}
) {
  if (!container) return;

  const {
    maxDirections = 6,
    cluster = 'all',
    phoneFriendly = false,
    freeStart = false,
    hideContrasts = false,
    sortBy = 'recommended',
    availableClusters = [],
    disabled = false,
  } = state;

  const hasActiveFilters =
    cluster !== 'all' || phoneFriendly || freeStart || hideContrasts || sortBy !== 'recommended';

  const topRow = createElement('div', 'explorer-controls-row');

  // Top 6 / All 12 segmented control
  const scopeGroup = createElement('div', 'scope-toggle-group');
  scopeGroup.setAttribute('role', 'group');
  scopeGroup.setAttribute('aria-label', 'Number of directions to display');

  const top6Btn = createElement(
    'button',
    `scope-toggle-btn ${maxDirections === 6 ? 'is-active' : ''}`,
    'Top 6 diverse'
  );
  top6Btn.type = 'button';
  top6Btn.disabled = disabled;
  top6Btn.setAttribute('aria-pressed', String(maxDirections === 6));
  top6Btn.addEventListener('click', () => onLimitChange?.(6));

  const all12Btn = createElement(
    'button',
    `scope-toggle-btn ${maxDirections === 12 ? 'is-active' : ''}`,
    'All 12 directions'
  );
  all12Btn.type = 'button';
  all12Btn.disabled = disabled;
  all12Btn.setAttribute('aria-pressed', String(maxDirections === 12));
  all12Btn.addEventListener('click', () => onLimitChange?.(12));

  scopeGroup.append(top6Btn, all12Btn);

  // Cluster dropdown
  const clusterWrap = createElement('div', 'control-select-wrap');
  const clusterLabel = createElement('label', 'control-label', 'Cluster');
  clusterLabel.setAttribute('for', 'filter-cluster-select');
  const clusterSelect = createElement('select', 'control-select');
  clusterSelect.id = 'filter-cluster-select';
  clusterSelect.disabled = disabled;

  const allOpt = createElement('option', '', 'All clusters');
  allOpt.value = 'all';
  clusterSelect.append(allOpt);
  availableClusters.forEach(({ id, label }) => {
    const opt = createElement('option', '', label);
    opt.value = id;
    clusterSelect.append(opt);
  });
  clusterSelect.value =
    cluster === 'all' || availableClusters.some((item) => item.id === cluster) ? cluster : 'all';
  clusterSelect.addEventListener('change', () => onFilterChange?.({ cluster: clusterSelect.value }));
  clusterWrap.append(clusterLabel, clusterSelect);

  // Sort dropdown
  const sortWrap = createElement('div', 'control-select-wrap');
  const sortLabel = createElement('label', 'control-label', 'Sort by');
  sortLabel.setAttribute('for', 'sort-directions-select');
  const sortSelect = createElement('select', 'control-select');
  sortSelect.id = 'sort-directions-select';
  sortSelect.disabled = disabled;

  const sortOptions = [
    ['recommended', 'Recommended order'],
    ['fit', 'Highest profile fit'],
    ['feasibility', 'Easiest for my setup'],
  ];
  sortOptions.forEach(([value, label]) => {
    const opt = createElement('option', '', label);
    opt.value = value;
    sortSelect.append(opt);
  });
  sortSelect.value = sortBy;
  sortSelect.addEventListener('change', () => onSortChange?.(sortSelect.value));
  sortWrap.append(sortLabel, sortSelect);

  topRow.append(scopeGroup, clusterWrap, sortWrap);

  // Practical filter chips row
  const chipsRow = createElement('div', 'filter-chips-row');

  const createFilterChip = (label, active, key) => {
    const btn = createElement('button', `filter-chip ${active ? 'is-active' : ''}`, label);
    btn.type = 'button';
    btn.disabled = disabled;
    btn.setAttribute('aria-pressed', String(active));
    btn.addEventListener('click', () => onFilterChange?.({ [key]: !active }));
    return btn;
  };

  chipsRow.append(
    createFilterChip('Phone-friendly', phoneFriendly, 'phoneFriendly'),
    createFilterChip('Free to start', freeStart, 'freeStart'),
    createFilterChip('Hide baseline contrasts', hideContrasts, 'hideContrasts')
  );

  if (hasActiveFilters) {
    const resetBtn = createElement('button', 'text-button filter-reset-btn', 'Reset filters');
    resetBtn.type = 'button';
    resetBtn.disabled = disabled;
    resetBtn.addEventListener('click', () => onResetFilters?.());
    chipsRow.append(resetBtn);
  }

  const children = [topRow, chipsRow];
  if (sortBy === 'feasibility') {
    children.push(
      createElement(
        'p',
        'sort-honesty-note',
        'Sorted by execution feasibility (device and weekly time), separate from profile fit.'
      )
    );
  }

  container.replaceChildren(...children);
}

export function renderLoadingSkeletons(container, count = 6) {
  if (!container) return;
  container.setAttribute('aria-busy', 'true');

  const srAnnouncement = createElement('p', 'sr-only', 'Loading opportunity directions…');
  const cards = [];
  for (let i = 0; i < count; i += 1) {
    const card = createElement('div', 'opportunity-card is-skeleton');
    card.setAttribute('aria-hidden', 'true');
    const tags = createElement('div', 'skeleton-row');
    tags.append(
      createElement('span', 'skeleton-pill'),
      createElement('span', 'skeleton-pill is-short')
    );
    card.append(
      tags,
      createElement('div', 'skeleton-line is-title'),
      createElement('div', 'skeleton-line'),
      createElement('div', 'skeleton-line is-medium'),
      createElement('div', 'skeleton-button')
    );
    cards.push(card);
  }

  container.replaceChildren(srAnnouncement, ...cards);
}

function createDetailBlock(title, content, badgeText = '') {
  const block = createElement('section', 'detail-block');
  const headingRow = createElement('div', 'detail-block-header');
  headingRow.append(createElement('h4', '', title));
  if (badgeText) {
    headingRow.append(createElement('span', 'detail-meta-badge', badgeText));
  }
  block.append(headingRow, content);
  return block;
}

function createOpportunityDetails(
  opportunity,
  { activeMode = 'transparent-rules', isOpen = false, onDetailsToggle } = {}
) {
  const details = createElement('details', 'card-details');
  details.open = Boolean(isOpen);
  details.append(createElement('summary', '', 'View details'));
  details.addEventListener('toggle', () => onDetailsToggle?.(opportunity.id, details.open));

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
    createDetailBlock('Potential careers or businesses', createList(opportunity.paths, 'plain-list'))
  );

  // Rejection-safe & constraint-adapted starter experiment
  const experiment = resolveDirectionExperiment(opportunity);
  if (experiment.text) {
    const expTitle = experiment.isContrast
      ? 'Baseline contrast reflection'
      : 'Try this experiment';
    const expBadge = experiment.isContrast
      ? 'Neutral comparison prompt'
      : experiment.isAdapted
        ? 'Adapted to your setup'
        : '';
    body.append(createDetailBlock(expTitle, createElement('p', '', experiment.text), expBadge));
  }

  // Rejection-safe next steps (catalog fallback permitted ONLY in explicit 'local-fallback' mode)
  const resolvedSteps = resolveDirectionNextSteps(opportunity, { mode: activeMode });
  if (resolvedSteps.steps.length > 0) {
    const stepsTitle =
      resolvedSteps.source === 'analysis' ? 'Suggested next steps' : 'First exploration steps';
    body.append(createDetailBlock(stepsTitle, createList(resolvedSteps.steps, 'plain-list')));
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
        createDetailBlock('Skills to develop', createList(opportunity.skillGaps, 'plain-list'))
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
        body.append(
          createDetailBlock(
            'Execution feasibility (separate)',
            createList(feasibilityLines, 'plain-list')
          )
        );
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
    if (typeof opportunity.analysis.caveat === 'string' && opportunity.analysis.caveat.trim()) {
      body.append(
        createDetailBlock(
          'Important context',
          createElement('p', '', opportunity.analysis.caveat.trim())
        )
      );
    }
  }

  details.append(body);
  return details;
}

function createOpportunityCard(
  opportunity,
  { activeMode = 'transparent-rules', selectedId, openDetailIds, onSelectToggle, onDetailsToggle } = {}
) {
  const isSelected = opportunity.id === selectedId;
  const isContrast = isRejectedContrastDirection(opportunity);
  const hasConflict = Boolean(opportunity.hasProfileConflict);

  const cardClasses = ['opportunity-card'];
  if (isSelected) cardClasses.push('is-selected');
  if (isContrast) cardClasses.push('is-contrast');

  const card = createElement('article', cardClasses.join(' '));
  card.dataset.directionId = opportunity.id;

  const tags = createElement('div', 'card-tags');
  const clusterLabel = formatClusterLabel(opportunity.domainCluster);
  if (clusterLabel) {
    tags.append(createElement('span', 'cluster-tag', clusterLabel));
  }
  tags.append(createElement('span', 'sample-tag', getOriginLabel(opportunity.origin)));

  if (isContrast) {
    tags.append(
      createElement(
        'span',
        hasConflict ? 'contrast-badge is-conflict' : 'contrast-badge',
        hasConflict ? 'Conflict noted · Baseline contrast' : 'Baseline contrast'
      )
    );
  } else if (hasConflict) {
    tags.append(createElement('span', 'contrast-badge is-conflict', 'Conflict noted'));
  }

  if (isSelected) {
    tags.append(createElement('span', 'selected-badge', 'Selected'));
  }

  // Strictly separate Profile Fit badge from Setup Feasibility badge on card face
  const metricsRow = createElement('div', 'card-metrics');
  if (Number.isFinite(opportunity.fitScore)) {
    const isZero = opportunity.fitScore === 0;
    const fitBadge = createElement(
      'span',
      isZero ? 'fit-score is-zero' : 'fit-score',
      isZero ? '0% fit (baseline)' : `${opportunity.fitScore}% fit`
    );
    metricsRow.append(fitBadge);
  } else {
    metricsRow.append(createElement('span', 'fit-score is-offline', 'Local baseline'));
  }

  const feasibility = getFeasibilitySummary(opportunity);
  const feasibilityTier = ALLOWED_FEASIBILITY_TIERS.has(feasibility.tier)
    ? feasibility.tier
    : 'unscored';
  const feasibilityBadge = createElement(
    'span',
    `feasibility-badge is-${feasibilityTier}`,
    `Setup: ${feasibility.label}`
  );
  metricsRow.append(feasibilityBadge);

  card.append(
    tags,
    metricsRow,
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
      createElement('p', 'interest-link', `Supports your goals: ${matchedGoals.join(', ')}`)
    );
  }

  const selectButton = createElement(
    'button',
    'btn btn-select',
    isSelected ? SELECT_BUTTON_ACTIVE_TEXT : SELECT_BUTTON_IDLE_TEXT
  );
  selectButton.type = 'button';
  selectButton.setAttribute('aria-pressed', String(isSelected));
  selectButton.addEventListener('click', () => onSelectToggle?.(opportunity.id));

  const isOpen = openDetailIds instanceof Set ? openDetailIds.has(opportunity.id) : false;
  card.append(
    createOpportunityDetails(opportunity, { activeMode, isOpen, onDetailsToggle }),
    selectButton
  );
  return card;
}

export function renderOpportunityGrid(
  container,
  directions,
  {
    totalUnfilteredCount = 0,
    selectedId = null,
    activeMode = 'transparent-rules',
    loadState = 'ready',
    openDetailIds = new Set(),
    onSelectToggle,
    onDetailsToggle,
    onResetFilters,
  } = {}
) {
  const cardMap = new Map();
  if (!container) return cardMap;

  container.setAttribute('aria-busy', 'false');

  if (!Array.isArray(directions) || directions.length === 0) {
    if (loadState === 'rate_limited' || loadState === 'validation_error') {
      container.replaceChildren(
        createStateMessage(
          loadState === 'rate_limited'
            ? 'Waiting for rate limit window'
            : 'Profile details need a quick review',
          'Use the notice above to retry once ready. Your prompt and saved profile remain intact.'
        )
      );
      return cardMap;
    }

    if (totalUnfilteredCount > 0 && onResetFilters) {
      const resetButton = createElement('button', 'btn btn-primary', 'Reset filters');
      resetButton.type = 'button';
      resetButton.addEventListener('click', () => onResetFilters());
      container.replaceChildren(
        createStateMessage(
          'No directions match your current filters',
          `All ${totalUnfilteredCount} loaded directions are hidden by your active cluster or filter choices.`,
          resetButton
        )
      );
      return cardMap;
    }

    const isApiMode = isSupportedOnlineMode(activeMode);
    container.replaceChildren(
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
    return cardMap;
  }

  const cards = directions.map((opportunity) => {
    const card = createOpportunityCard(opportunity, {
      activeMode,
      selectedId,
      openDetailIds,
      onSelectToggle,
      onDetailsToggle,
    });
    cardMap.set(opportunity.id, card);
    return card;
  });

  container.replaceChildren(...cards);
  return cardMap;
}

/**
 * Patches selection state in-place across mounted cards so open <details>
 * panels remain open and keyboard focus stays on the clicked button.
 */
export function patchCardSelectionState(cardMap, selectedId) {
  if (!(cardMap instanceof Map)) return;

  for (const [id, card] of cardMap.entries()) {
    const isSelected = id === selectedId;
    card.classList.toggle('is-selected', isSelected);

    const tags = card.querySelector('.card-tags');
    if (tags) {
      const existingBadge = tags.querySelector('.selected-badge');
      if (isSelected && !existingBadge) {
        tags.append(createElement('span', 'selected-badge', 'Selected'));
      } else if (!isSelected && existingBadge) {
        existingBadge.remove();
      }
    }

    const selectButton = card.querySelector('.btn-select');
    if (selectButton) {
      selectButton.setAttribute('aria-pressed', String(isSelected));
      selectButton.textContent = isSelected
        ? SELECT_BUTTON_ACTIVE_TEXT
        : SELECT_BUTTON_IDLE_TEXT;
    }
  }
}

export function renderSelectionStatus(
  container,
  selectedDirection,
  { isHiddenByView = false, onClear } = {}
) {
  if (!container) return;

  if (!selectedDirection) {
    container.replaceChildren(
      createElement(
        'p',
        '',
        'No direction selected yet. Choose one you would like to explore and it will be saved in this browser.'
      )
    );
    return;
  }

  const message = createElement('p');
  message.append('Your current direction: ', createElement('strong', '', selectedDirection.title));
  if (isHiddenByView) {
    message.append(
      document.createTextNode(' (saved — currently outside your active filter or Top 6 view)')
    );
  }

  const clearButton = createElement('button', 'text-button', 'Clear selection');
  clearButton.type = 'button';
  clearButton.addEventListener('click', () => onClear?.());

  container.replaceChildren(message, clearButton);
}

export function renderModeNotice(element, mode, disclaimer) {
  if (!element) return;
  const meta = getModeMetadata(mode, disclaimer);
  element.hidden = false;
  element.classList.toggle('is-api-active', Boolean(meta.isApiActive));
  element.replaceChildren(
    createElement('strong', '', meta.title),
    document.createTextNode(meta.body)
  );
}

export function renderServiceStatus(element, { ok, loading = false, researchConfigured, mode, isRateLimited = false } = {}) {
  if (!element) return;

  if (loading) {
    element.className = 'service-status';
    element.textContent = 'Connecting to Skinfo AI…';
    return;
  }

  if (isRateLimited) {
    element.className = 'service-status is-warning';
    element.textContent = 'Rate limit active — waiting to retry';
    return;
  }

  if (!ok) {
    element.className = 'service-status is-offline';
    element.textContent = 'Backend offline — using local catalog ranking';
    return;
  }

  const researchLabel = researchConfigured ? 'live research ready' : 'live research off';
  element.className = 'service-status is-online';
  element.textContent = `Backend connected (${mode}; ${researchLabel})`;
}

export function renderErrorBanner(
  bannerEl,
  alertEl,
  countdownEl,
  actionsEl,
  errorState,
  { onRetry, onDismiss } = {}
) {
  if (!bannerEl || !alertEl || !countdownEl || !actionsEl) return;

  if (!errorState) {
    bannerEl.hidden = true;
    alertEl.textContent = '';
    countdownEl.textContent = '';
    countdownEl.hidden = true;
    actionsEl.replaceChildren();
    return;
  }

  const safeKind = ALLOWED_ERROR_KINDS.has(errorState.kind) ? errorState.kind : 'error';
  bannerEl.hidden = false;
  bannerEl.className = `discovery-error-banner is-${safeKind}`;

  // Only update the alert text when the alert message changes (never on every 1s countdown tick).
  const alertMessage = errorState.alertMessage || 'Unable to refresh directions right now.';
  if (alertEl.textContent !== alertMessage) {
    alertEl.textContent = alertMessage;
  }

  if (errorState.countdownText) {
    countdownEl.textContent = errorState.countdownText;
    countdownEl.hidden = false;
  } else {
    countdownEl.textContent = '';
    countdownEl.hidden = true;
  }

  const buttons = [];
  if (onRetry && errorState.showRetry !== false) {
    const retryBtn = createElement(
      'button',
      'btn btn-secondary btn-small',
      errorState.retryLabel || 'Retry backend'
    );
    retryBtn.type = 'button';
    retryBtn.disabled = Boolean(errorState.retryDisabled);
    retryBtn.addEventListener('click', () => onRetry());
    buttons.push(retryBtn);
  }
  if (onDismiss && errorState.dismissible) {
    const dismissBtn = createElement('button', 'text-button', 'Dismiss');
    dismissBtn.type = 'button';
    dismissBtn.addEventListener('click', () => onDismiss());
    buttons.push(dismissBtn);
  }
  actionsEl.replaceChildren(...buttons);
}

export function updateErrorCountdownText(countdownEl, actionsEl, secondsRemaining) {
  if (countdownEl) {
    if (secondsRemaining > 0) {
      countdownEl.textContent = `You can refresh again in ${secondsRemaining}s.`;
      countdownEl.hidden = false;
    } else {
      countdownEl.textContent = 'Rate limit window cleared — you can retry now.';
      countdownEl.hidden = false;
    }
  }
  if (actionsEl) {
    const retryBtn = actionsEl.querySelector('button.btn');
    if (retryBtn) {
      retryBtn.disabled = secondsRemaining > 0;
    }
  }
}
