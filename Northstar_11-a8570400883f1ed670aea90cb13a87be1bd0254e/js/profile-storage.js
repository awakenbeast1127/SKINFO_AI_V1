export const LEGACY_PROFILE_STORAGE_KEY = 'northstar.onboarding.draft';
export const PROFILE_STORAGE_KEY = 'skinfo.onboarding.draft';
export const ONBOARDING_VIEWS = ['step-1', 'step-2', 'step-3', 'step-4', 'review'];

export const MAX_DISCOVERY_PROMPT_LENGTH = 1000;
export const MAX_INTEREST_ITEMS = 30;
export const MAX_LIST_ITEM_LENGTH = 100;
export const STANDARD_INTERESTS = [
  'Artificial Intelligence',
  'Technology',
  'Entrepreneurship',
  'Content Creation',
  'Design',
  'Finance',
  'Psychology',
  'Science',
  'Writing',
  'Business',
];

const SCHEMA_VERSION = 1;
const MAX_FREE_TEXT_LENGTH = 1000;
const MAX_GOAL_OTHER_LENGTH = 300;
const MAX_WEEKLY_HOURS = 168;
const ALLOWED_EQUIPMENT = new Set(['', 'full', 'limited', 'phone', 'none']);
const ALLOWED_BUDGET = new Set(['', 'none', 'some', 'tight']);
const INT_STRING_RE = /^\d+$/;

const PAYLOAD_CANONICAL_KEYS = [
  'achievements',
  'activities',
  'budget',
  'customInterests',
  'discoveryPrompt',
  'equipment',
  'goalOther',
  'goalTypes',
  'industries',
  'interests',
  'limitations',
  'longTermGoals',
  'projects',
  'shortTermGoals',
  'softSkills',
  'technicalSkills',
  'weeklyHours',
];

export const ANSWER_DEFAULTS = {
  discoveryPrompt: '',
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

function isPlainObject(value) {
  return Boolean(value) && typeof value === 'object' && !Array.isArray(value);
}

function nowIso() {
  return new Date().toISOString();
}

function sanitizeStringArray(value) {
  if (!Array.isArray(value)) return [];
  return value.filter((item) => typeof item === 'string');
}

function sanitizeBoundedList(value, maxItems = MAX_INTEREST_ITEMS, maxItemLength = MAX_LIST_ITEM_LENGTH) {
  if (!Array.isArray(value)) return [];
  const seen = new Set();
  const result = [];

  for (const item of value) {
    if (typeof item !== 'string') continue;
    const trimmed = item.trim().slice(0, maxItemLength);
    if (!trimmed) continue;
    const key = trimmed.toLowerCase();
    if (seen.has(key)) continue;
    seen.add(key);
    result.push(trimmed);
    if (result.length >= maxItems) break;
  }

  return result;
}

function sanitizeBoundedText(value, maxLength = MAX_FREE_TEXT_LENGTH) {
  if (typeof value === 'string') {
    return value.trim().slice(0, maxLength);
  }
  if (Array.isArray(value)) {
    return value
      .filter((item) => typeof item === 'string')
      .map((item) => item.trim())
      .filter(Boolean)
      .join(', ')
      .slice(0, maxLength);
  }
  return '';
}

function sanitizeWeeklyHours(value) {
  if (typeof value === 'number') {
    if (Number.isInteger(value) && value >= 1 && value <= MAX_WEEKLY_HOURS) {
      return String(value);
    }
    return '';
  }
  if (typeof value !== 'string') return '';
  const trimmed = value.trim();
  if (!INT_STRING_RE.test(trimmed)) return '';
  const hours = Number.parseInt(trimmed, 10);
  if (!Number.isInteger(hours) || hours < 1 || hours > MAX_WEEKLY_HOURS) return '';
  return String(hours);
}

function sanitizeAllowedValue(value, allowedSet) {
  if (typeof value !== 'string') return '';
  const normalized = value.trim().toLowerCase();
  return allowedSet.has(normalized) ? normalized : '';
}

function isQuotaExceededError(error) {
  if (!error || typeof error !== 'object') return false;
  const name = String(error.name || '');
  const code = error.code;
  return (
    name === 'QuotaExceededError' ||
    name === 'NS_ERROR_DOM_QUOTA_REACHED' ||
    code === 22 ||
    code === 1014
  );
}

function isSecurityError(error) {
  if (!error || typeof error !== 'object') return false;
  return String(error.name || '') === 'SecurityError';
}

export function createEmptyDraft() {
  return {
    schemaVersion: SCHEMA_VERSION,
    view: 'step-1',
    revision: 1,
    updatedAt: nowIso(),
    customInterests: [],
    answers: structuredClone(ANSWER_DEFAULTS),
  };
}

function mergeAnswers(saved) {
  const merged = structuredClone(ANSWER_DEFAULTS);
  if (!isPlainObject(saved)) return merged;

  Object.keys(ANSWER_DEFAULTS).forEach((key) => {
    const value = saved[key];
    const isList = Array.isArray(ANSWER_DEFAULTS[key]);
    if (isList) {
      if (Array.isArray(value)) {
        merged[key] = sanitizeStringArray(value);
      }
    } else if (typeof value === 'string') {
      merged[key] = value;
    }
  });
  return merged;
}

function normalizeDraft(saved) {
  if (!isPlainObject(saved)) return null;

  const schemaVersion =
    Number.isInteger(saved.schemaVersion) && saved.schemaVersion >= 1
      ? saved.schemaVersion
      : SCHEMA_VERSION;

  const revision =
    Number.isInteger(saved.revision) && saved.revision >= 1 ? saved.revision : 1;

  const updatedAt =
    typeof saved.updatedAt === 'string' &&
    saved.updatedAt.trim() &&
    !Number.isNaN(Date.parse(saved.updatedAt))
      ? saved.updatedAt
      : nowIso();

  return {
    schemaVersion,
    view: ONBOARDING_VIEWS.includes(saved.view) ? saved.view : 'step-1',
    revision,
    updatedAt,
    customInterests: sanitizeStringArray(saved.customInterests),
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
  if (!target || typeof target.getItem !== 'function') return null;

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
    if (!target || typeof target.setItem !== 'function') {
      return { ok: false, reason: 'unavailable' };
    }

    const normalized = normalizeDraft(draft);
    if (!normalized) {
      return { ok: false, reason: 'error' };
    }

    target.setItem(PROFILE_STORAGE_KEY, JSON.stringify(normalized));
    return { ok: true };
  } catch (error) {
    if (isQuotaExceededError(error)) {
      return { ok: false, reason: 'quota' };
    }
    if (isSecurityError(error)) {
      return { ok: false, reason: 'unavailable' };
    }
    return { ok: false, reason: 'error' };
  }
}

export function clearProfileDraft(storage = undefined) {
  try {
    const target = storage === undefined ? getDefaultStorage() : storage;
    if (!target || typeof target.removeItem !== 'function') return;
    target.removeItem(PROFILE_STORAGE_KEY);
    target.removeItem(LEGACY_PROFILE_STORAGE_KEY);
  } catch {
    // Ignored on purpose: there is nothing saved to remove.
  }
}

export function buildProfilePayload(draft) {
  const hasAnswers = isPlainObject(draft) && isPlainObject(draft.answers);
  const source = hasAnswers ? draft.answers : isPlainObject(draft) ? draft : {};
  const rawCustomInterests =
    isPlainObject(draft) && Array.isArray(draft.customInterests) ? draft.customInterests : [];

  return {
    interests: sanitizeBoundedList(source.interests, MAX_INTEREST_ITEMS, MAX_LIST_ITEM_LENGTH),
    customInterests: sanitizeBoundedList(
      rawCustomInterests,
      MAX_INTEREST_ITEMS,
      MAX_LIST_ITEM_LENGTH
    ),
    discoveryPrompt: sanitizeBoundedText(source.discoveryPrompt, MAX_DISCOVERY_PROMPT_LENGTH),
    industries: sanitizeBoundedText(source.industries, MAX_FREE_TEXT_LENGTH),
    activities: sanitizeBoundedText(source.activities, MAX_FREE_TEXT_LENGTH),
    technicalSkills: sanitizeBoundedText(source.technicalSkills, MAX_FREE_TEXT_LENGTH),
    softSkills: sanitizeBoundedText(source.softSkills, MAX_FREE_TEXT_LENGTH),
    projects: sanitizeBoundedText(source.projects, MAX_FREE_TEXT_LENGTH),
    achievements: sanitizeBoundedText(source.achievements, MAX_FREE_TEXT_LENGTH),
    goalTypes: sanitizeBoundedList(source.goalTypes, MAX_INTEREST_ITEMS, MAX_LIST_ITEM_LENGTH),
    goalOther: sanitizeBoundedText(source.goalOther, MAX_GOAL_OTHER_LENGTH),
    shortTermGoals: sanitizeBoundedText(source.shortTermGoals, MAX_FREE_TEXT_LENGTH),
    longTermGoals: sanitizeBoundedText(source.longTermGoals, MAX_FREE_TEXT_LENGTH),
    weeklyHours: sanitizeWeeklyHours(source.weeklyHours),
    equipment: sanitizeAllowedValue(source.equipment, ALLOWED_EQUIPMENT),
    budget: sanitizeAllowedValue(source.budget, ALLOWED_BUDGET),
    limitations: sanitizeBoundedText(source.limitations, MAX_FREE_TEXT_LENGTH),
  };
}

export function computeProfileSignature(draft) {
  const payload = buildProfilePayload(draft);
  const canonical = {};
  for (const key of PAYLOAD_CANONICAL_KEYS) {
    canonical[key] = payload[key];
  }
  return JSON.stringify(canonical);
}

export function addInterestToDraft(draft, interestName, storage = undefined) {
  const base = normalizeDraft(draft) ?? createEmptyDraft();
  if (typeof interestName !== 'string') {
    return { draft: base, added: false, reason: 'empty', saveResult: null };
  }

  const trimmed = interestName.trim();
  if (!trimmed) {
    return { draft: base, added: false, reason: 'empty', saveResult: null };
  }
  if (trimmed.length > MAX_LIST_ITEM_LENGTH) {
    return { draft: base, added: false, reason: 'too_long', saveResult: null };
  }

  const normalizedKey = trimmed.toLowerCase();
  const standardMatch = STANDARD_INTERESTS.find(
    (item) => item.toLowerCase() === normalizedKey
  );
  const canonicalValue = standardMatch ?? trimmed;

  const alreadyExists = base.answers.interests.some(
    (item) => item.trim().toLowerCase() === normalizedKey
  );
  if (alreadyExists) {
    return { draft: base, added: false, reason: 'duplicate', saveResult: null };
  }

  if (base.answers.interests.length >= MAX_INTEREST_ITEMS) {
    return { draft: base, added: false, reason: 'limit_reached', saveResult: null };
  }

  const nextCustomInterests = [...base.customInterests];
  if (
    !standardMatch &&
    !nextCustomInterests.some((item) => item.trim().toLowerCase() === normalizedKey) &&
    nextCustomInterests.length < MAX_INTEREST_ITEMS
  ) {
    nextCustomInterests.push(canonicalValue);
  }

  const nextDraft = {
    ...base,
    revision: base.revision + 1,
    updatedAt: nowIso(),
    customInterests: nextCustomInterests,
    answers: {
      ...base.answers,
      interests: [...base.answers.interests, canonicalValue],
    },
  };

  const saveResult = saveProfileDraft(nextDraft, storage);
  return { draft: nextDraft, added: true, saveResult };
}

export function removeInterestFromDraft(draft, interestName, storage = undefined) {
  const base = normalizeDraft(draft) ?? createEmptyDraft();
  const targetKey = typeof interestName === 'string' ? interestName.trim().toLowerCase() : '';
  if (!targetKey) {
    return { draft: base, removed: false, saveResult: null };
  }

  const nextInterests = base.answers.interests.filter(
    (item) => item.trim().toLowerCase() !== targetKey
  );
  const nextCustomInterests = base.customInterests.filter(
    (item) => item.trim().toLowerCase() !== targetKey
  );

  const removed =
    nextInterests.length !== base.answers.interests.length ||
    nextCustomInterests.length !== base.customInterests.length;

  if (!removed) {
    return { draft: base, removed: false, saveResult: null };
  }

  const nextDraft = {
    ...base,
    revision: base.revision + 1,
    updatedAt: nowIso(),
    customInterests: nextCustomInterests,
    answers: {
      ...base.answers,
      interests: nextInterests,
    },
  };

  const saveResult = saveProfileDraft(nextDraft, storage);
  return { draft: nextDraft, removed: true, saveResult };
}

export function updateDiscoveryPromptInDraft(draft, promptText, storage = undefined) {
  const base = normalizeDraft(draft) ?? createEmptyDraft();
  const raw = typeof promptText === 'string' ? promptText : '';
  const clamped = raw.length > MAX_DISCOVERY_PROMPT_LENGTH;
  const bounded = clamped ? raw.slice(0, MAX_DISCOVERY_PROMPT_LENGTH) : raw;

  const nextDraft = {
    ...base,
    revision: base.revision + 1,
    updatedAt: nowIso(),
    answers: {
      ...base.answers,
      discoveryPrompt: bounded,
    },
  };

  const saveResult = saveProfileDraft(nextDraft, storage);
  return { draft: nextDraft, clamped, saveResult };
}
