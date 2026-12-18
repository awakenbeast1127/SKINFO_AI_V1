export const LEGACY_PROFILE_STORAGE_KEY = 'northstar.onboarding.draft';
export const PROFILE_STORAGE_KEY = 'skinfo.onboarding.draft';
export const ONBOARDING_VIEWS = ['step-1', 'step-2', 'step-3', 'step-4', 'review'];

export const ANSWER_DEFAULTS = {
  interests: [],
  industries: '',
  activities: '',
  technicalSkills: '',
  softSkills: '',
  projects: '',
  achievements: '',
  goalTypes: [],
  goalOther: '',
  shortTermGoals: '',
  longTermGoals: '',
  weeklyHours: '',
  equipment: '',
  budget: '',
  limitations: '',
};

export const EQUIPMENT_OPTIONS = {
  full: 'Yes, I have a computer and reliable internet',
  limited: 'I have a computer, but my internet is unreliable',
  phone: 'I mainly use a phone',
  none: 'I have no reliable access right now',
};

export const BUDGET_OPTIONS = {
  none: 'No, budget is not a concern',
  some: 'Some, but I can spend a little',
  tight: 'Very tight, I need free options',
};

export function createEmptyDraft() {
  return {
    view: 'step-1',
    customInterests: [],
    answers: structuredClone(ANSWER_DEFAULTS),
  };
}

function mergeAnswers(saved) {
  const merged = structuredClone(ANSWER_DEFAULTS);
  Object.keys(ANSWER_DEFAULTS).forEach((key) => {
    const value = saved?.[key];
    const isList = Array.isArray(ANSWER_DEFAULTS[key]);
    if (isList ? Array.isArray(value) : typeof value === 'string') {
      merged[key] = value;
    }
  });
  return merged;
}

function normalizeDraft(saved) {
  if (!saved || typeof saved !== 'object') return null;

  return {
    view: ONBOARDING_VIEWS.includes(saved.view) ? saved.view : 'step-1',
    customInterests: Array.isArray(saved.customInterests)
      ? saved.customInterests.filter((value) => typeof value === 'string')
      : [],
    answers: mergeAnswers(saved.answers),
  };
}

function parseStoredDraft(storage, key) {
  try {
    const raw = storage.getItem(key);
    if (!raw) return null;
    return normalizeDraft(JSON.parse(raw));
  } catch {
    return null;
  }
}

function getDefaultStorage() {
  try {
    return globalThis.localStorage ?? null;
  } catch {
    return null;
  }
}

// Returns null when nothing usable is saved, so callers can show an empty or error state.
export function readProfileDraft(storage = undefined) {
  const target = storage === undefined ? getDefaultStorage() : storage;
  if (!target) return null;

  const current = parseStoredDraft(target, PROFILE_STORAGE_KEY);
  if (current) return current;

  const legacy = parseStoredDraft(target, LEGACY_PROFILE_STORAGE_KEY);
  if (legacy) {
    saveProfileDraft(legacy, target);
    return legacy;
  }

  return null;
}

// Storage can be unavailable (for example in some private browsing modes); the app still works for the visit.
export function saveProfileDraft(draft, storage = undefined) {
  try {
    const target = storage === undefined ? getDefaultStorage() : storage;
    target?.setItem(PROFILE_STORAGE_KEY, JSON.stringify(draft));
  } catch {
    // Ignored on purpose: answers simply won't survive a refresh.
  }
}

export function clearProfileDraft(storage = undefined) {
  try {
    const target = storage === undefined ? getDefaultStorage() : storage;
    target?.removeItem(PROFILE_STORAGE_KEY);
    target?.removeItem(LEGACY_PROFILE_STORAGE_KEY);
  } catch {
    // Ignored on purpose: there is nothing saved to remove.
  }
}
