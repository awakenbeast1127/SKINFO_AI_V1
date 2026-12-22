import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';

import {
  BUDGET_OPTIONS,
  EQUIPMENT_OPTIONS,
  LEGACY_PROFILE_STORAGE_KEY,
  MAX_DISCOVERY_PROMPT_LENGTH,
  MAX_INTEREST_ITEMS,
  MAX_LIST_ITEM_LENGTH,
  PROFILE_STORAGE_KEY,
  STANDARD_INTERESTS,
  addInterestToDraft,
  buildProfilePayload,
  clearProfileDraft,
  computeProfileSignature,
  createEmptyDraft,
  readProfileDraft,
  removeInterestFromDraft,
  saveProfileDraft,
  updateDiscoveryPromptInDraft,
} from '../js/profile-storage.js';
import {
  NEUTRAL_CONTRAST_EXPERIMENT_FALLBACK,
  buildFallbackProfileInsights,
  createDiscoveryCache,
  filterAndSortDirections,
  formatClusterLabel,
  formatScoreDimensionLine,
  getFeasibilitySummary,
  getModeMetadata,
  getOriginLabel,
  isRejectedContrastDirection,
  isSupportedOnlineMode,
  isValidDirection,
  normalizeDiscoveryResponse,
  rankOpportunities,
  resolveDirectionExperiment,
  resolveDirectionNextSteps,
  sanitizeDirectionForDisplay,
  selectLocalFallbackDirections,
} from '../js/recommendation-engine.js';
import { renderOpportunityGrid } from '../js/discovery-renderers.js';
import { DIRECTIONS_CATALOG, SAMPLE_OPPORTUNITIES } from '../js/opportunity-data.js';
import {
  ApiError,
  discoverDirections,
  evaluateEvidence,
  getHealth,
  getRecommendations,
  searchResearch,
} from '../js/api.js';

const PROJECT_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');

function createMemoryStorage(initial = {}) {
  const store = new Map(Object.entries(initial));
  return {
    getItem: (key) => (store.has(key) ? store.get(key) : null),
    setItem: (key, value) => store.set(key, String(value)),
    removeItem: (key) => store.delete(key),
  };
}

test('readProfileDraft migrates legacy northstar draft to skinfo key safely', () => {
  const legacyDraft = createEmptyDraft();
  legacyDraft.view = 'step-3';
  legacyDraft.answers.interests = ['Artificial Intelligence'];
  legacyDraft.answers.weeklyHours = '6';

  const storage = createMemoryStorage({
    [LEGACY_PROFILE_STORAGE_KEY]: JSON.stringify(legacyDraft),
  });

  const loaded = readProfileDraft(storage);
  assert.equal(loaded.view, 'step-3');
  assert.deepEqual(loaded.answers.interests, ['Artificial Intelligence']);
  assert.equal(loaded.answers.weeklyHours, '6');

  const migratedRaw = storage.getItem(PROFILE_STORAGE_KEY);
  assert.ok(migratedRaw, 'legacy draft should be copied into skinfo.onboarding.draft');
  assert.equal(JSON.parse(migratedRaw).answers.weeklyHours, '6');
  assert.ok(storage.getItem(LEGACY_PROFILE_STORAGE_KEY), 'legacy key should not be destructively wiped on read');
});

test('saveProfileDraft and clearProfileDraft handle skinfo and legacy keys', () => {
  const storage = createMemoryStorage({
    [LEGACY_PROFILE_STORAGE_KEY]: '{"view":"step-1"}',
  });
  const draft = createEmptyDraft();
  draft.answers.interests = ['Design'];

  saveProfileDraft(draft, storage);
  assert.equal(readProfileDraft(storage).answers.interests[0], 'Design');

  clearProfileDraft(storage);
  assert.equal(storage.getItem(PROFILE_STORAGE_KEY), null);
  assert.equal(storage.getItem(LEGACY_PROFILE_STORAGE_KEY), null);
});

test('existing skinfo draft takes precedence over legacy northstar draft and malformed data is safe', () => {
  const skinfoDraft = createEmptyDraft();
  skinfoDraft.answers.interests = ['Technology'];
  const legacyDraft = createEmptyDraft();
  legacyDraft.answers.interests = ['Finance'];

  const both = createMemoryStorage({
    [PROFILE_STORAGE_KEY]: JSON.stringify(skinfoDraft),
    [LEGACY_PROFILE_STORAGE_KEY]: JSON.stringify(legacyDraft),
  });
  assert.deepEqual(readProfileDraft(both).answers.interests, ['Technology']);

  const corrupt = createMemoryStorage({
    [PROFILE_STORAGE_KEY]: '{broken-json',
    [LEGACY_PROFILE_STORAGE_KEY]: JSON.stringify(legacyDraft),
  });
  assert.deepEqual(readProfileDraft(corrupt).answers.interests, ['Finance']);

  const allCorrupt = createMemoryStorage({
    [PROFILE_STORAGE_KEY]: '{broken',
    [LEGACY_PROFILE_STORAGE_KEY]: 'not-json',
  });
  assert.equal(readProfileDraft(allCorrupt), null);
});

test('profile-storage handles SecurityError when globalThis.localStorage getter throws', () => {
  const descriptor = Object.getOwnPropertyDescriptor(globalThis, 'localStorage');
  Object.defineProperty(globalThis, 'localStorage', {
    configurable: true,
    get() {
      const err = new Error('Storage access denied');
      err.name = 'SecurityError';
      throw err;
    },
  });

  try {
    assert.equal(readProfileDraft(), null);
    assert.doesNotThrow(() => saveProfileDraft(createEmptyDraft()));
    assert.doesNotThrow(() => clearProfileDraft());
  } finally {
    if (descriptor) {
      Object.defineProperty(globalThis, 'localStorage', descriptor);
    } else {
      delete globalThis.localStorage;
    }
  }
});

test('rankOpportunities ranks matching interests and goals first', () => {
  const opps = [
    { id: 'a', interestTags: ['Design'], goalTags: ['Build a career'] },
    { id: 'b', interestTags: ['Artificial Intelligence', 'Technology'], goalTags: ['Create projects'] },
  ];

  const ranked = rankOpportunities(opps, ['Artificial Intelligence', 'Technology'], ['Create projects']);
  assert.equal(ranked[0].id, 'b');
  assert.equal(ranked[0].totalMatchCount, 3);
  assert.equal(ranked[1].totalMatchCount, 0);
});

test('api client calls health, recommendations, research search, and evidence evaluate endpoints', async () => {
  const calls = [];
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async (url, options) => {
    calls.push({ url, options });
    return {
      ok: true,
      json: async () => ({ status: 'ok' }),
    };
  };

  try {
    await getHealth();
    await getRecommendations({ interests: ['Technology'] }, [{ id: 'x' }]);
    await searchResearch({ query: 'student robotics projects', maxResults: 4, topic: 'general' });
    await evaluateEvidence('student robotics projects', [{ title: 'T', url: 'https://example.org', snippet: 'S' }]);
  } finally {
    globalThis.fetch = originalFetch;
  }

  assert.equal(calls.length, 4);
  assert.equal(calls[0].url, '/api/v1/health');
  assert.equal(calls[0].options.method, 'GET');
  assert.equal(calls[1].url, '/api/v1/recommendations');
  assert.equal(calls[2].url, '/api/v1/research/search');
  assert.equal(JSON.parse(calls[2].options.body).max_results, 4);
  assert.equal(calls[3].url, '/api/v1/research/evaluate');
});

test('api client surfaces backend detail on error without crashing', async () => {
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async () => ({
    ok: false,
    status: 503,
    json: async () => ({ detail: 'Live research is not configured.' }),
  });

  try {
    await assert.rejects(
      () => searchResearch({ query: 'student ai projects' }),
      /Live research is not configured\./
    );
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test('DIRECTIONS_CATALOG loads shared 12-direction catalog covering all onboarding interests', () => {
  const expectedInterests = [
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

  assert.equal(DIRECTIONS_CATALOG.length, 12);
  assert.equal(SAMPLE_OPPORTUNITIES, DIRECTIONS_CATALOG);

  const covered = new Set(DIRECTIONS_CATALOG.flatMap((item) => item.interestTags));
  for (const interest of expectedInterests) {
    assert.ok(covered.has(interest), `shared catalog should cover onboarding interest "${interest}"`);
  }
});

test('selectLocalFallbackDirections ranks non-AI profiles accurately across distinct domain clusters', () => {
  const result = selectLocalFallbackDirections(
    DIRECTIONS_CATALOG,
    ['Design', 'Psychology'],
    ['Build a career', 'Explore possibilities'],
    { maxDirections: 6 }
  );

  assert.equal(result.directions.length, 6);
  const topIds = result.directions.slice(0, 3).map((item) => item.id);
  assert.ok(topIds.includes('ux-product-design'));
  assert.ok(topIds.includes('behavioral-product-research'));

  assert.equal(result.diversitySummary.totalCandidatesEvaluated, 12);
  assert.equal(result.diversitySummary.selectedCount, 6);
  assert.equal(result.diversitySummary.clusterCount, 6);
  assert.ok(result.directions.every((item) => item.origin === 'local_catalog_fallback'));
});

test('selectLocalFallbackDirections applies cluster round-robin and handles empty catalog', () => {
  const synthetic = [
    { id: 'a1', domainCluster: 'alpha', interestTags: ['Design'], goalTags: ['Create projects'] },
    { id: 'a2', domainCluster: 'alpha', interestTags: ['Design'], goalTags: ['Create projects'] },
    { id: 'b1', domainCluster: 'beta', interestTags: ['Science'], goalTags: [] },
  ];

  const diverse = selectLocalFallbackDirections(synthetic, ['Design'], ['Create projects'], {
    maxDirections: 3,
  });
  assert.deepEqual(
    diverse.directions.map((item) => item.id),
    ['a1', 'b1', 'a2']
  );
  assert.equal(diverse.diversitySummary.clusterCount, 2);

  const empty = selectLocalFallbackDirections([], ['Design'], ['Create projects']);
  assert.deepEqual(empty.directions, []);
  assert.equal(empty.diversitySummary.selectedCount, 0);
});

test('formatClusterLabel and getOriginLabel map known and fallback values cleanly', () => {
  assert.equal(formatClusterLabel('design-ux'), 'Design & UX');
  assert.equal(formatClusterLabel('custom-robotics-lab'), 'Custom Robotics Lab');
  assert.equal(formatClusterLabel(''), '');

  assert.equal(getOriginLabel('curated_baseline'), 'Curated baseline');
  assert.equal(getOriginLabel('local_catalog_fallback'), 'Local baseline');
  assert.equal(getOriginLabel(undefined), 'Baseline direction');
});

test('discoverDirections calls /api/v1/discovery/directions with profile and maxDirections', async () => {
  const calls = [];
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async (url, options) => {
    calls.push({ url, options });
    return {
      ok: true,
      json: async () => ({
        mode: 'transparent-rules',
        disclaimer: 'Exploratory options only.',
        diversitySummary: { clusterCount: 6, selectedCount: 6, note: 'Spanning 6 clusters.' },
        directions: [],
      }),
    };
  };

  try {
    await discoverDirections({ interests: ['Science', 'Writing'] });
    await discoverDirections({ interests: ['Finance'] }, { maxDirections: 4 });
  } finally {
    globalThis.fetch = originalFetch;
  }

  assert.equal(calls.length, 2);
  assert.equal(calls[0].url, '/api/v1/discovery/directions');
  assert.equal(calls[0].options.method, 'POST');
  assert.deepEqual(JSON.parse(calls[0].options.body), {
    profile: { interests: ['Science', 'Writing'] },
    maxDirections: 6,
  });
  assert.deepEqual(JSON.parse(calls[1].options.body), {
    profile: { interests: ['Finance'] },
    maxDirections: 4,
  });
});

test('D1 regression: normalizeDiscoveryResponse preserves explicit empty directions array', () => {
  const normalized = normalizeDiscoveryResponse({
    mode: 'transparent-rules',
    disclaimer: 'Exploratory options only.',
    diversitySummary: {
      totalCandidatesEvaluated: 0,
      selectedCount: 0,
      distinctClustersRepresented: [],
      clusterCount: 0,
      note: 'No candidate directions were available.',
    },
    directions: [],
  });

  assert.equal(normalized.mode, 'transparent-rules');
  assert.deepEqual(normalized.directions, []);
  assert.equal(normalized.diversitySummary.selectedCount, 0);
});

test('D2 regression: normalizeDiscoveryResponse rejects malformed payloads and filters broken items', () => {
  assert.throws(() => normalizeDiscoveryResponse(null), /invalid response/i);
  assert.throws(() => normalizeDiscoveryResponse({}), /invalid response/i);
  assert.throws(() => normalizeDiscoveryResponse({ directions: 'not-an-array' }), /invalid response/i);
  assert.throws(
    () => normalizeDiscoveryResponse({ mode: 'transparent-rules', directions: [{ id: 'broken' }] }),
    /no valid direction records/i
  );

  const validSample = DIRECTIONS_CATALOG[0];
  assert.equal(isValidDirection(validSample), true);
  assert.equal(isValidDirection({ id: 'incomplete', title: 'Missing arrays' }), false);

  const mixed = normalizeDiscoveryResponse({
    mode: 'transparent-rules',
    disclaimer: 'Exploratory only.',
    directions: [
      { ...validSample, matchedInterests: ['Artificial Intelligence'] },
      { id: 'corrupt', title: 'Missing skills & paths' },
      null,
    ],
  });

  assert.equal(mixed.directions.length, 1);
  assert.equal(mixed.directions[0].id, validSample.id);
  assert.equal(mixed.diversitySummary, null);
});

test('D3 regression: sanitizeDirectionForDisplay and formatScoreDimensionLine guard missing or non-array fields', () => {
  const dirty = sanitizeDirectionForDisplay({
    ...DIRECTIONS_CATALOG[0],
    matchedInterests: 'Artificial Intelligence',
    matchedGoals: 42,
    knownSkills: null,
    skillGaps: ['Prompt writing', 123, ''],
    uncertainties: 'not-a-list',
    analysis: {
      summary: '   ',
      strengths: 'not-an-array',
      nextSteps: ['Try one step', null],
      caveat: undefined,
    },
  });

  assert.deepEqual(dirty.matchedInterests, []);
  assert.deepEqual(dirty.matchedGoals, []);
  assert.deepEqual(dirty.knownSkills, []);
  assert.deepEqual(dirty.skillGaps, ['Prompt writing']);
  assert.deepEqual(dirty.uncertainties, []);
  assert.equal(dirty.analysis.summary, '');
  assert.deepEqual(dirty.analysis.strengths, []);
  assert.deepEqual(dirty.analysis.nextSteps, ['Try one step']);
  assert.equal(dirty.analysis.caveat, '');

  const nonObjectAnalysis = sanitizeDirectionForDisplay({
    ...DIRECTIONS_CATALOG[0],
    analysis: 'unexpected-string',
  });
  assert.equal(nonObjectAnalysis.analysis, null);

  assert.equal(
    formatScoreDimensionLine('Interest fit', { score: 35, max: 35 }),
    'Interest fit: 35/35'
  );
  assert.equal(
    formatScoreDimensionLine('Skill fit', { score: 0, max: 0, detail: 'Not provided.' }),
    'Skill fit: not scored — Not provided.'
  );
  assert.equal(formatScoreDimensionLine('Missing', null), null);
});

test('discoverDirections handles non-JSON HTTP error bodies cleanly (e.g. offline proxy 500)', async () => {
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async () => ({
    ok: false,
    status: 500,
    json: async () => {
      throw new SyntaxError('Unexpected token E in JSON');
    },
  });

  try {
    await assert.rejects(() => discoverDirections({ interests: ['Design'] }), /API request failed: 500/);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test('selectLocalFallbackDirections handles empty and incomplete profiles safely', () => {
  const emptyProfile = selectLocalFallbackDirections(DIRECTIONS_CATALOG, [], []);
  assert.equal(emptyProfile.directions.length, 6);
  assert.equal(emptyProfile.diversitySummary.clusterCount, 6);
  assert.ok(emptyProfile.directions.every((d) => d.totalMatchCount === 0));

  const incompleteProfile = selectLocalFallbackDirections(DIRECTIONS_CATALOG, ['Finance'], []);
  assert.equal(incompleteProfile.directions.length, 6);
  assert.equal(incompleteProfile.directions[0].id, 'data-storytelling-finance');
});

/* ============================================================================
 * M4.3 — Profile Storage, Validation Parity, Resilience & Signature Tests
 * ========================================================================== */

test('M4.3 profile-storage: draft schema defaults, legacy migration, and STANDARD_INTERESTS parity', () => {
  const expectedStandard = [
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
  assert.deepEqual(STANDARD_INTERESTS, expectedStandard);

  const empty = createEmptyDraft();
  assert.equal(empty.schemaVersion, 1);
  assert.equal(empty.revision, 1);
  assert.equal(empty.answers.discoveryPrompt, '');
  assert.ok(!Number.isNaN(Date.parse(empty.updatedAt)));

  const legacyWithoutPrompt = {
    view: 'step-2',
    customInterests: ['Robotics', 42, null],
    answers: {
      interests: ['Science', 123, null],
      goalTypes: ['Create projects', { bad: true }],
      weeklyHours: '5',
    },
  };
  const storage = createMemoryStorage({
    [LEGACY_PROFILE_STORAGE_KEY]: JSON.stringify(legacyWithoutPrompt),
  });

  const migrated = readProfileDraft(storage);
  assert.equal(migrated.schemaVersion, 1);
  assert.equal(migrated.revision, 1);
  assert.equal(migrated.view, 'step-2');
  assert.equal(migrated.answers.discoveryPrompt, '');
  assert.deepEqual(migrated.answers.interests, ['Science']);
  assert.deepEqual(migrated.answers.goalTypes, ['Create projects']);
  assert.deepEqual(migrated.customInterests, ['Robotics']);
});

test('M4.3 profile-storage: rejects non-object JSON (arrays/primitives) and handles QuotaExceededError / SecurityError', () => {
  for (const invalidRaw of ['[]', '123', '"hello"', 'null', 'true', '{corrupt']) {
    const storage = createMemoryStorage({ [PROFILE_STORAGE_KEY]: invalidRaw });
    assert.equal(readProfileDraft(storage), null, `Should return null for stored ${invalidRaw}`);
  }

  const quotaStorage = {
    getItem: () => null,
    setItem: () => {
      const err = new Error('Quota exceeded');
      err.name = 'QuotaExceededError';
      throw err;
    },
    removeItem: () => {},
  };
  const quotaRes = saveProfileDraft(createEmptyDraft(), quotaStorage);
  assert.deepEqual(quotaRes, { ok: false, reason: 'quota' });

  const secStorage = {
    getItem: () => null,
    setItem: () => {
      const err = new Error('Denied');
      err.name = 'SecurityError';
      throw err;
    },
    removeItem: () => {},
  };
  const secRes = saveProfileDraft(createEmptyDraft(), secStorage);
  assert.deepEqual(secRes, { ok: false, reason: 'unavailable' });

  assert.deepEqual(saveProfileDraft(createEmptyDraft(), null), {
    ok: false,
    reason: 'unavailable',
  });
  assert.deepEqual(saveProfileDraft([], createMemoryStorage()), {
    ok: false,
    reason: 'error',
  });

  const okStorage = createMemoryStorage();
  assert.deepEqual(saveProfileDraft(createEmptyDraft(), okStorage), { ok: true });
});

test('M4.3 profile-storage: updateDiscoveryPromptInDraft clamps to 1000 chars and increments revision', () => {
  const storage = createMemoryStorage();
  const base = createEmptyDraft();

  const shortRes = updateDiscoveryPromptInDraft(base, 'I enjoy biology and design.', storage);
  assert.equal(shortRes.clamped, false);
  assert.equal(shortRes.draft.answers.discoveryPrompt, 'I enjoy biology and design.');
  assert.equal(shortRes.draft.revision, base.revision + 1);
  assert.deepEqual(shortRes.saveResult, { ok: true });

  const longPrompt = 'a'.repeat(MAX_DISCOVERY_PROMPT_LENGTH + 75);
  const clampedRes = updateDiscoveryPromptInDraft(shortRes.draft, longPrompt, storage);
  assert.equal(clampedRes.clamped, true);
  assert.equal(clampedRes.draft.answers.discoveryPrompt.length, MAX_DISCOVERY_PROMPT_LENGTH);
  assert.equal(clampedRes.draft.revision, shortRes.draft.revision + 1);
});

test('M4.3 profile-storage: addInterestToDraft and removeInterestFromDraft enforce caps, dedupe, and sync both lists', () => {
  const storage = createMemoryStorage();
  let draft = createEmptyDraft();

  // Empty & oversized rejections
  assert.equal(addInterestToDraft(draft, '   ', storage).reason, 'empty');
  assert.equal(
    addInterestToDraft(draft, 'x'.repeat(MAX_LIST_ITEM_LENGTH + 1), storage).reason,
    'too_long'
  );

  // Standard interest is NOT copied into customInterests
  const addStd = addInterestToDraft(draft, 'psychology', storage);
  assert.equal(addStd.added, true);
  assert.deepEqual(addStd.draft.answers.interests, ['Psychology']);
  assert.deepEqual(addStd.draft.customInterests, []);
  draft = addStd.draft;

  // Case-insensitive duplicate rejected
  const dupRes = addInterestToDraft(draft, 'PSYCHOLOGY', storage);
  assert.equal(dupRes.added, false);
  assert.equal(dupRes.reason, 'duplicate');

  // Non-standard interest IS recorded in both interests and customInterests
  const addCustom = addInterestToDraft(draft, 'Climate Tech', storage);
  assert.equal(addCustom.added, true);
  assert.deepEqual(addCustom.draft.answers.interests, ['Psychology', 'Climate Tech']);
  assert.deepEqual(addCustom.draft.customInterests, ['Climate Tech']);
  draft = addCustom.draft;

  // Removing custom interest removes case-insensitively from BOTH arrays
  const remCustom = removeInterestFromDraft(draft, 'climate tech', storage);
  assert.equal(remCustom.removed, true);
  assert.deepEqual(remCustom.draft.answers.interests, ['Psychology']);
  assert.deepEqual(remCustom.draft.customInterests, []);
  assert.equal(remCustom.draft.revision, draft.revision + 1);
  draft = remCustom.draft;

  // Removing nonexistent interest is a no-op
  const remMissing = removeInterestFromDraft(draft, 'Nonexistent', storage);
  assert.equal(remMissing.removed, false);

  // 30-item cap enforcement
  const fullDraft = createEmptyDraft();
  fullDraft.answers.interests = Array.from({ length: MAX_INTEREST_ITEMS }, (_, i) => `Topic ${i + 1}`);
  const overCap = addInterestToDraft(fullDraft, 'Topic 31', storage);
  assert.equal(overCap.added, false);
  assert.equal(overCap.reason, 'limit_reached');
});

test('M4.3 profile-storage: buildProfilePayload enforces all 17 backend ProfilePayload bounds', () => {
  const dirtyDraft = {
    view: 'review',
    revision: 9,
    customInterests: [
      ...Array.from({ length: 35 }, (_, i) => `Custom ${i + 1}`),
      'z'.repeat(150),
    ],
    answers: {
      discoveryPrompt: 'p'.repeat(1200),
      interests: [
        'Design',
        'design', // case-insensitive duplicate
        'i'.repeat(140),
        ...Array.from({ length: 35 }, (_, i) => `Int ${i}`),
      ],
      industries: '  healthcare  ',
      activities: 'a'.repeat(1100),
      technicalSkills: 's'.repeat(1050),
      softSkills: 'teamwork',
      projects: 'campus app',
      achievements: 'club lead',
      goalTypes: ['Create projects', 'create projects'],
      goalOther: 'g'.repeat(400),
      shortTermGoals: 'st'.repeat(600),
      longTermGoals: 'lt'.repeat(600),
      weeklyHours: '999', // invalid (>168) -> sanitized to ''
      equipment: 'tablet', // invalid -> sanitized to ''
      budget: 'unlimited', // invalid -> sanitized to ''
      limitations: 'l'.repeat(1200),
    },
  };

  const payload = buildProfilePayload(dirtyDraft);
  const expectedKeys = [
    'interests',
    'customInterests',
    'discoveryPrompt',
    'industries',
    'activities',
    'technicalSkills',
    'softSkills',
    'projects',
    'achievements',
    'goalTypes',
    'goalOther',
    'shortTermGoals',
    'longTermGoals',
    'weeklyHours',
    'equipment',
    'budget',
    'limitations',
  ];
  assert.deepEqual(Object.keys(payload).sort(), [...expectedKeys].sort());
  assert.equal(payload.discoveryPrompt.length, 1000);
  assert.equal(payload.activities.length, 1000);
  assert.equal(payload.technicalSkills.length, 1000);
  assert.equal(payload.shortTermGoals.length, 1000);
  assert.equal(payload.longTermGoals.length, 1000);
  assert.equal(payload.limitations.length, 1000);
  assert.equal(payload.goalOther.length, 300);
  assert.equal(payload.interests.length, 30);
  assert.ok(payload.interests.every((item) => item.length <= 100));
  assert.equal(payload.customInterests.length, 30);
  assert.deepEqual(payload.goalTypes, ['Create projects']);
  assert.equal(payload.weeklyHours, '');
  assert.equal(payload.equipment, '');
  assert.equal(payload.budget, '');

  // Valid weeklyHours / equipment / budget preserved; floats/zeros/bools rejected
  assert.equal(buildProfilePayload({ answers: { weeklyHours: 12, equipment: 'PHONE', budget: 'Tight' } }).weeklyHours, '12');
  assert.equal(buildProfilePayload({ answers: { weeklyHours: '6', equipment: 'PHONE', budget: 'Tight' } }).equipment, 'phone');
  assert.equal(buildProfilePayload({ answers: { weeklyHours: '6', equipment: 'PHONE', budget: 'Tight' } }).budget, 'tight');
  for (const badHours of [0, -2, 169, '0', '6.5', 'abc', true]) {
    assert.equal(buildProfilePayload({ answers: { weeklyHours: badHours } }).weeklyHours, '');
  }
});

test('M4.3 profile-storage: computeProfileSignature ignores metadata and changes on every one of 17 fields', () => {
  const baseA = createEmptyDraft();
  const baseB = {
    ...createEmptyDraft(),
    view: 'review',
    revision: 99,
    updatedAt: '2026-01-01T00:00:00.000Z',
  };
  assert.equal(computeProfileSignature(baseA), computeProfileSignature(baseB));

  const baseSig = computeProfileSignature(baseA);
  const fieldMutations = [
    (d) => { d.answers.discoveryPrompt = 'I like biology'; },
    (d) => { d.answers.interests = ['Science']; },
    (d) => { d.customInterests = ['Robotics']; },
    (d) => { d.answers.industries = 'Healthcare'; },
    (d) => { d.answers.activities = 'Sketching'; },
    (d) => { d.answers.technicalSkills = 'Python'; },
    (d) => { d.answers.softSkills = 'Writing'; },
    (d) => { d.answers.projects = 'Portfolio'; },
    (d) => { d.answers.achievements = 'Award'; },
    (d) => { d.answers.goalTypes = ['Create projects']; },
    (d) => { d.answers.goalOther = 'Publish zine'; },
    (d) => { d.answers.shortTermGoals = 'Ship prototype'; },
    (d) => { d.answers.longTermGoals = 'Lead research'; },
    (d) => { d.answers.weeklyHours = '5'; },
    (d) => { d.answers.equipment = 'phone'; },
    (d) => { d.answers.budget = 'tight'; },
    (d) => { d.answers.limitations = 'Evenings only'; },
  ];

  assert.equal(fieldMutations.length, 17);
  for (let i = 0; i < fieldMutations.length; i += 1) {
    const mutated = createEmptyDraft();
    fieldMutations[i](mutated);
    assert.notEqual(
      computeProfileSignature(mutated),
      baseSig,
      `Mutation #${i + 1} must change profile signature`
    );
  }
});

/* ============================================================================
 * M4.3 — API Client (ApiError, 429/422/413/500, Retry-After, Abort & Timeout)
 * ========================================================================== */

test('M4.3 api: parses 429 Retry-After (numeric & HTTP-date) and M3 error envelope cleanly', async () => {
  const originalFetch = globalThis.fetch;

  try {
    // Numeric Retry-After
    globalThis.fetch = async () => ({
      ok: false,
      status: 429,
      headers: new Headers({ 'Retry-After': '25', 'X-Request-ID': 'hdr-req-1' }),
      json: async () => ({
        detail: 'Rate limit exceeded. Please wait before trying again.',
        error: {
          code: 'rate_limit_exceeded',
          message: 'Rate limit exceeded. Please wait before trying again.',
          requestId: 'body-req-429',
        },
      }),
    });

    await assert.rejects(
      () => discoverDirections({ interests: ['Science'] }),
      (err) => {
        assert.ok(err instanceof ApiError);
        assert.equal(err.status, 429);
        assert.equal(err.code, 'rate_limit_exceeded');
        assert.equal(err.isRateLimit, true);
        assert.equal(err.isValidationError, false);
        assert.equal(err.retryAfterSeconds, 25);
        assert.equal(err.requestId, 'body-req-429');
        assert.equal(err.isAbort, false);
        assert.equal(err.isTimeout, false);
        return true;
      }
    );

    // HTTP-date Retry-After (~30s in future)
    const futureDate = new Date(Date.now() + 30_000).toUTCString();
    globalThis.fetch = async () => ({
      ok: false,
      status: 429,
      headers: new Headers({ 'Retry-After': futureDate, 'X-Request-ID': 'hdr-date-1' }),
      json: async () => ({
        error: { code: 'rate_limit_exceeded', message: 'Slow down.' },
      }),
    });

    await assert.rejects(
      () => discoverDirections({ interests: ['Science'] }),
      (err) => {
        assert.ok(err instanceof ApiError);
        assert.equal(err.isRateLimit, true);
        assert.equal(err.requestId, 'hdr-date-1');
        assert.ok(
          Number.isInteger(err.retryAfterSeconds) &&
            err.retryAfterSeconds >= 20 &&
            err.retryAfterSeconds <= 40
        );
        return true;
      }
    );

    // Invalid/zero Retry-After degrades to null safely
    globalThis.fetch = async () => ({
      ok: false,
      status: 429,
      headers: new Headers({ 'Retry-After': '0' }),
      json: async () => ({ detail: 'Too many requests.' }),
    });

    await assert.rejects(
      () => discoverDirections({ interests: ['Science'] }),
      (err) => {
        assert.ok(err instanceof ApiError);
        assert.equal(err.retryAfterSeconds, null);
        return true;
      }
    );
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test('M4.3 api: classifies 422 detail[], 413, 400, and 500 without exposing raw objects', async () => {
  const originalFetch = globalThis.fetch;

  try {
    // 422 FastAPI validation error array
    globalThis.fetch = async () => ({
      ok: false,
      status: 422,
      headers: new Headers({ 'X-Request-ID': 'req-422' }),
      json: async () => ({
        detail: [
          { loc: ['body', 'profile', 'discoveryPrompt'], msg: 'discoveryPrompt must be at most 1000 characters.' },
          { loc: ['body', 'profile', 'discoveryPrompt'], msg: 'discoveryPrompt must be at most 1000 characters.' },
          { loc: ['body', 'profile', 'weeklyHours'], msg: 'weeklyHours must be between 1 and 168.' },
        ],
        error: {
          code: 'validation_error',
          message: 'Request validation failed.',
          requestId: 'req-422',
        },
      }),
    });

    await assert.rejects(
      () => discoverDirections({ discoveryPrompt: 'x'.repeat(1001) }),
      (err) => {
        assert.ok(err instanceof ApiError);
        assert.equal(err.status, 422);
        assert.equal(err.code, 'validation_error');
        assert.equal(err.isValidationError, true);
        assert.equal(err.isRateLimit, false);
        assert.equal(err.requestId, 'req-422');
        assert.equal(
          err.message,
          'discoveryPrompt must be at most 1000 characters.; weeklyHours must be between 1 and 168.'
        );
        return true;
      }
    );

    // 413 Payload Too Large
    globalThis.fetch = async () => ({
      ok: false,
      status: 413,
      headers: new Headers({ 'X-Request-ID': 'req-413' }),
      json: async () => ({
        detail: 'Request body exceeds maximum allowed size.',
        error: { code: 'payload_too_large', message: 'Request body exceeds maximum allowed size.', requestId: 'req-413' },
      }),
    });

    await assert.rejects(
      () => discoverDirections({}),
      (err) => {
        assert.ok(err instanceof ApiError);
        assert.equal(err.status, 413);
        assert.equal(err.code, 'payload_too_large');
        assert.equal(err.isValidationError, true);
        return true;
      }
    );

    // 500 internal error
    globalThis.fetch = async () => ({
      ok: false,
      status: 500,
      headers: new Headers({ 'X-Request-ID': 'req-500' }),
      json: async () => ({
        detail: 'An unexpected internal server error occurred.',
        error: { code: 'internal_server_error', message: 'An unexpected internal server error occurred.', requestId: 'req-500' },
      }),
    });

    await assert.rejects(
      () => discoverDirections({}),
      (err) => {
        assert.ok(err instanceof ApiError);
        assert.equal(err.status, 500);
        assert.equal(err.isValidationError, false);
        assert.equal(err.isRateLimit, false);
        return true;
      }
    );
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test('M4.3 api: distinguishes caller AbortController cancel vs timeout vs network error', async () => {
  const originalFetch = globalThis.fetch;

  try {
    // 1. Pre-aborted signal
    const preAborted = new AbortController();
    preAborted.abort();
    let fetchCalled = false;
    globalThis.fetch = async () => {
      fetchCalled = true;
      return { ok: true, json: async () => ({}) };
    };

    await assert.rejects(
      () => discoverDirections({}, { signal: preAborted.signal }),
      (err) => {
        assert.ok(err instanceof ApiError);
        assert.equal(err.isAbort, true);
        assert.equal(err.isTimeout, false);
        assert.equal(err.code, 'aborted');
        return true;
      }
    );
    assert.equal(fetchCalled, false);

    // 2. In-flight caller abort
    const inflightController = new AbortController();
    globalThis.fetch = (_url, { signal }) =>
      new Promise((_resolve, reject) => {
        signal.addEventListener('abort', () => {
          const abortErr = new Error('The operation was aborted.');
          abortErr.name = 'AbortError';
          reject(abortErr);
        });
      });

    const inflightPromise = discoverDirections({}, { signal: inflightController.signal, timeoutMs: 5000 });
    inflightController.abort();

    await assert.rejects(
      () => inflightPromise,
      (err) => {
        assert.ok(err instanceof ApiError);
        assert.equal(err.isAbort, true);
        assert.equal(err.isTimeout, false);
        return true;
      }
    );

    // 3. Timeout
    await assert.rejects(
      () => discoverDirections({}, { timeoutMs: 25 }),
      (err) => {
        assert.ok(err instanceof ApiError);
        assert.equal(err.isTimeout, true);
        assert.equal(err.isAbort, false);
        assert.equal(err.code, 'timeout');
        return true;
      }
    );

    // 4. Network error
    globalThis.fetch = async () => {
      throw new TypeError('Failed to fetch');
    };
    await assert.rejects(
      () => getHealth({ timeoutMs: 2000 }),
      (err) => {
        assert.ok(err instanceof ApiError);
        assert.equal(err.code, 'network_error');
        assert.equal(err.isTimeout, false);
        assert.equal(err.isAbort, false);
        return true;
      }
    );
  } finally {
    globalThis.fetch = originalFetch;
  }
});

/* ============================================================================
 * M4.3 — Recommendation Engine (Insights, Rejection Safety, Filter/Sort, Cache)
 * ========================================================================== */

test('M4.3 engine: normalizeDiscoveryResponse preserves profileInsights, adaptedExperiment, contrast flags, and hybrid mode', () => {
  const sample = DIRECTIONS_CATALOG[0];
  const normalized = normalizeDiscoveryResponse({
    mode: 'hybrid',
    disclaimer: 'Validated hybrid exploratory output.',
    diversitySummary: {
      totalCandidatesEvaluated: 12,
      selectedCount: 1,
      distinctClustersRepresented: [sample.domainCluster],
      clusterCount: 1,
      note: 'Selected 1 direction.',
    },
    profileInsights: {
      explicitInterests: ['Science', 99],
      inferredThemes: [
        {
          theme: 'Design',
          source: 'inferred_natural_language',
          matchedCues: ['wireframing', ''],
          note: 'Exploratory cue only.',
        },
      ],
      extractedThemes: [
        { theme: 'Science', source: 'explicit_interest', matchedCues: [], note: 'Confirmed.' },
      ],
      rejectedThemes: [
        { theme: 'Technology', scope: 'field', matchedCues: ['coding'], note: 'Excluded from fit.' },
        { theme: 'Syntax', scope: 'activity', matchedCues: ['heavy syntax'], note: 'Activity note.' },
      ],
      conflicts: [
        {
          conflictId: 'c1',
          kind: 'explicit_interest_vs_rejection',
          topic: 'Technology',
          summary: 'Selected Technology while rejecting coding.',
          clarificationQuestion: 'Do you want to remove Technology?',
        },
      ],
      activeConstraints: [
        { kind: 'equipment', level: 'constrained', label: 'Phone-first', detail: 'Uses phone.' },
      ],
      missingSignals: [
        { field: 'skills', label: 'Skills missing', detail: 'Add skills.' },
      ],
      summaryNote: 'Summary note.',
    },
    directions: [
      {
        ...sample,
        adaptedExperiment: 'Neutral contrast reflection prompt.',
        isRejectedContrast: true,
        hasProfileConflict: true,
        analysis: {
          summary: 'Contrast summary',
          strengths: [],
          nextSteps: ['Clarify your preference before trying hands-on tasks.'],
          caveat: 'Rejected primary theme.',
        },
      },
    ],
  });

  assert.equal(normalized.mode, 'hybrid');
  assert.equal(isSupportedOnlineMode('hybrid'), true);
  assert.equal(isSupportedOnlineMode('transparent-rules'), true);
  assert.equal(isSupportedOnlineMode('local-fallback'), false);
  assert.equal(getModeMetadata('hybrid').isApiActive, true);
  assert.match(getModeMetadata('hybrid').title, /hybrid/i);
  assert.equal(getModeMetadata('local-fallback').isApiActive, false);

  assert.deepEqual(normalized.profileInsights.explicitInterests, ['Science']);
  assert.equal(normalized.profileInsights.inferredThemes[0].theme, 'Design');
  assert.deepEqual(normalized.profileInsights.inferredThemes[0].matchedCues, ['wireframing']);
  assert.equal(normalized.profileInsights.rejectedThemes.length, 2);
  assert.equal(normalized.profileInsights.rejectedThemes[0].scope, 'field');
  assert.equal(normalized.profileInsights.rejectedThemes[1].scope, 'activity');
  assert.equal(normalized.profileInsights.conflicts.length, 1);
  assert.equal(normalized.profileInsights.conflicts[0].kind, 'explicit_interest_vs_rejection');

  const dir = normalized.directions[0];
  assert.equal(dir.adaptedExperiment, 'Neutral contrast reflection prompt.');
  assert.equal(dir.isRejectedContrast, true);
  assert.equal(dir.hasProfileConflict, true);
  assert.equal(isRejectedContrastDirection(dir), true);
  assert.deepEqual(dir.resourceProfile, { requiresComputer: true, freeEntryAvailable: true });
});

test('M4.3 engine: rejection-safe resolveDirectionExperiment and resolveDirectionNextSteps never leak raw coding steps', () => {
  const webCatalog = DIRECTIONS_CATALOG.find((item) => item.id === 'indie-web-microtools');
  assert.ok(webCatalog);

  // 1. Rejected contrast direction with neutral adaptedExperiment & neutral analysis.nextSteps
  const rejectedDirection = sanitizeDirectionForDisplay({
    ...webCatalog,
    isRejectedContrast: true,
    adaptedExperiment: 'Skip hands-on coding and reflect on what puts you off.',
    analysis: {
      summary: 'Baseline contrast.',
      strengths: [],
      nextSteps: ['Note what specifically makes coding unappealing compared to biology.'],
      caveat: 'Rejected primary theme.',
    },
  });

  const expRes = resolveDirectionExperiment(rejectedDirection);
  assert.equal(expRes.text, 'Skip hands-on coding and reflect on what puts you off.');
  assert.equal(expRes.isContrast, true);
  assert.equal(expRes.isAdapted, false);

  const stepsRes = resolveDirectionNextSteps(rejectedDirection);
  assert.equal(stepsRes.source, 'analysis');
  assert.deepEqual(stepsRes.steps, [
    'Note what specifically makes coding unappealing compared to biology.',
  ]);
  assert.ok(
    !stepsRes.steps.some((step) => webCatalog.nextExplorationSteps.includes(step)),
    'Raw catalog nextExplorationSteps must NEVER leak when analysis is present'
  );

  // 2. Online direction with analysis present but empty nextSteps STILL must NOT leak raw nextExplorationSteps
  const emptyAnalysisSteps = sanitizeDirectionForDisplay({
    ...webCatalog,
    isRejectedContrast: true,
    analysis: {
      summary: 'Contrast.',
      strengths: [],
      nextSteps: [],
      caveat: '',
    },
  });
  const emptyStepsRes = resolveDirectionNextSteps(emptyAnalysisSteps);
  assert.deepEqual(emptyStepsRes, { steps: [], source: 'none' });

  // 3. Constraint-adapted non-contrast direction marks isAdapted: true
  const adaptedNonContrast = sanitizeDirectionForDisplay({
    ...webCatalog,
    isRejectedContrast: false,
    adaptedExperiment: 'Sketch a single-screen calculator on paper first.',
  });
  assert.deepEqual(resolveDirectionExperiment(adaptedNonContrast), {
    text: 'Sketch a single-screen calculator on paper first.',
    isAdapted: true,
    isContrast: false,
  });

  // 4. Offline local-fallback direction (no analysis) falls back cleanly to catalog experiment & steps
  //    ONLY when mode === 'local-fallback' is passed explicitly; omitting mode fails closed.
  const offlineDirection = sanitizeDirectionForDisplay({ ...webCatalog });
  assert.deepEqual(resolveDirectionExperiment(offlineDirection), {
    text: webCatalog.experiment,
    isAdapted: false,
    isContrast: false,
  });
  assert.deepEqual(resolveDirectionNextSteps(offlineDirection), {
    steps: [],
    source: 'none',
  });
  const offlineSteps = resolveDirectionNextSteps(offlineDirection, { mode: 'local-fallback' });
  assert.equal(offlineSteps.source, 'catalog');
  assert.deepEqual(offlineSteps.steps, webCatalog.nextExplorationSteps);
});

test('M4.3 fail-closed hardening: rejected contrast & explicit mode guards never leak raw coding content', () => {
  const webCatalog = DIRECTIONS_CATALOG.find((item) => item.id === 'indie-web-microtools');
  assert.ok(webCatalog);
  const rawCodingExperiment = webCatalog.experiment;
  const rawCodingSteps = webCatalog.nextExplorationSteps;
  assert.ok(rawCodingExperiment.toLowerCase().includes('calculator'));
  assert.ok(rawCodingSteps.length > 0);

  // Case (1): Rejected contrast with missing / null / whitespace-only adaptedExperiment and coding raw experiment
  for (const missingAdapted of [undefined, null, '', '   ']) {
    const dir = sanitizeDirectionForDisplay({
      ...webCatalog,
      isRejectedContrast: true,
      adaptedExperiment: missingAdapted,
    });
    const res = resolveDirectionExperiment(dir);
    assert.equal(res.isContrast, true);
    assert.equal(res.isAdapted, false);
    assert.equal(res.text, NEUTRAL_CONTRAST_EXPERIMENT_FALLBACK);
    assert.notEqual(res.text, rawCodingExperiment);
    assert.equal(res.text.toLowerCase().includes('calculator'), false);
  }

  // Case (2): Rejected contrast with missing analysis and coding catalog nextExplorationSteps
  //           MUST fail closed across ALL modes and omitted mode.
  const rejectedNoAnalysis = sanitizeDirectionForDisplay({
    ...webCatalog,
    isRejectedContrast: true,
    analysis: null,
  });
  for (const modeArg of [
    { mode: 'transparent-rules' },
    { mode: 'hybrid' },
    { mode: 'local-fallback' },
    'local-fallback',
    {},
    undefined,
  ]) {
    assert.deepEqual(
      resolveDirectionNextSteps(rejectedNoAnalysis, modeArg),
      { steps: [], source: 'none' },
      `Rejected contrast must never expose catalog steps for modeArg=${JSON.stringify(modeArg)}`
    );
  }

  // Case (3): Online non-rejected direction ('transparent-rules' & 'hybrid') with missing analysis
  //           MUST fail closed to { steps: [], source: 'none' }.
  const onlineNoAnalysis = sanitizeDirectionForDisplay({
    ...webCatalog,
    isRejectedContrast: false,
    analysis: null,
  });
  for (const onlineMode of ['transparent-rules', 'hybrid', 'llm-assisted', '']) {
    assert.deepEqual(
      resolveDirectionNextSteps(onlineNoAnalysis, { mode: onlineMode }),
      { steps: [], source: 'none' },
      `Online/unknown mode "${onlineMode}" with missing analysis must not leak catalog steps`
    );
  }

  // Case (4): Offline 'local-fallback' non-rejected direction retains catalog experiment & steps.
  assert.deepEqual(resolveDirectionExperiment(onlineNoAnalysis), {
    text: rawCodingExperiment,
    isAdapted: false,
    isContrast: false,
  });
  assert.deepEqual(resolveDirectionNextSteps(onlineNoAnalysis, { mode: 'local-fallback' }), {
    steps: rawCodingSteps,
    source: 'catalog',
  });
  assert.deepEqual(resolveDirectionNextSteps(onlineNoAnalysis, 'local-fallback'), {
    steps: rawCodingSteps,
    source: 'catalog',
  });

  // Case (5a): Normal & adapted online direction behavior unchanged.
  const adaptedOnline = sanitizeDirectionForDisplay({
    ...webCatalog,
    isRejectedContrast: false,
    adaptedExperiment: 'Sketch a single-screen calculator on paper first.',
    analysis: {
      summary: 'Strong tech alignment.',
      strengths: ['Matches Technology'],
      nextSteps: ['Write down 3 inputs and outputs on paper.'],
      caveat: 'Test with a friend.',
    },
  });
  assert.deepEqual(resolveDirectionExperiment(adaptedOnline), {
    text: 'Sketch a single-screen calculator on paper first.',
    isAdapted: true,
    isContrast: false,
  });
  assert.deepEqual(resolveDirectionNextSteps(adaptedOnline, { mode: 'transparent-rules' }), {
    steps: ['Write down 3 inputs and outputs on paper.'],
    source: 'analysis',
  });
  assert.deepEqual(resolveDirectionNextSteps(adaptedOnline, { mode: 'hybrid' }), {
    steps: ['Write down 3 inputs and outputs on paper.'],
    source: 'analysis',
  });

  // Case (5b): Renderer integration — renderOpportunityGrid threads explicit activeMode cleanly
  function createMiniNode(tag) {
    return {
      tagName: String(tag).toUpperCase(),
      className: '',
      textContent: '',
      dataset: {},
      attributes: new Map(),
      children: [],
      setAttribute(name, value) { this.attributes.set(name, String(value)); },
      getAttribute(name) { return this.attributes.get(name) ?? null; },
      addEventListener() {},
      append(...nodes) { this.children.push(...nodes); },
      replaceChildren(...nodes) { this.children = [...nodes]; },
    };
  }
  function collectText(node) {
    if (!node) return '';
    if (typeof node === 'string') return node;
    return [node.textContent || '', ...(node.children || []).map(collectText)].join(' ');
  }

  const prevDocument = globalThis.document;
  globalThis.document = {
    createElement: (tag) => createMiniNode(tag),
    createTextNode: (text) => ({ textContent: String(text), children: [] }),
  };

  try {
    // Online rejected contrast with missing adaptedExperiment & missing analysis -> neutral fallback, 0 coding leak
    const onlineRejectedContainer = createMiniNode('div');
    renderOpportunityGrid(
      onlineRejectedContainer,
      [
        sanitizeDirectionForDisplay({
          ...webCatalog,
          isRejectedContrast: true,
          adaptedExperiment: null,
          analysis: null,
        }),
      ],
      { activeMode: 'transparent-rules' }
    );
    const rejectedRenderedText = collectText(onlineRejectedContainer);
    assert.ok(rejectedRenderedText.includes(NEUTRAL_CONTRAST_EXPERIMENT_FALLBACK));
    assert.equal(rejectedRenderedText.includes(rawCodingExperiment), false);
    assert.equal(rejectedRenderedText.includes(rawCodingSteps[0]), false);

    // Online non-rejected with missing analysis -> no catalog nextExplorationSteps rendered
    const onlineMissingContainer = createMiniNode('div');
    renderOpportunityGrid(onlineMissingContainer, [onlineNoAnalysis], { activeMode: 'hybrid' });
    const onlineMissingText = collectText(onlineMissingContainer);
    assert.equal(onlineMissingText.includes(rawCodingSteps[0]), false);

    // Omitted activeMode on renderOpportunityGrid MUST also fail closed (default 'transparent-rules')
    const defaultModeContainer = createMiniNode('div');
    renderOpportunityGrid(defaultModeContainer, [onlineNoAnalysis]);
    const defaultModeText = collectText(defaultModeContainer);
    assert.equal(defaultModeText.includes(rawCodingSteps[0]), false);

    // Offline local-fallback non-rejected -> preserves catalog experiment & First exploration steps
    const offlineContainer = createMiniNode('div');
    renderOpportunityGrid(offlineContainer, [onlineNoAnalysis], { activeMode: 'local-fallback' });
    const offlineText = collectText(offlineContainer);
    assert.ok(offlineText.includes(rawCodingExperiment));
    assert.ok(offlineText.includes('First exploration steps'));
    assert.ok(offlineText.includes(rawCodingSteps[0]));
  } finally {
    if (prevDocument === undefined) delete globalThis.document;
    else globalThis.document = prevDocument;
  }
});

test('M4.3 engine: getFeasibilitySummary separates setup feasibility honestly online and offline without NaN', () => {
  // Fits setup (>= 0.7 and not constrained/tight)
  const fits = getFeasibilitySummary({
    scoreBreakdown: {
      resourceCompatibility: { score: 8, max: 10, status: 'compatible' },
      timeFeasibility: { score: 8, max: 10, status: 'strong' },
    },
  });
  assert.equal(fits.tier, 'fits');
  assert.equal(fits.label, 'Fits your setup');
  assert.equal(fits.numericScore, 0.8);

  // Constrained / tight status forces 'workarounds' even if ratio is high
  const constrained = getFeasibilitySummary({
    scoreBreakdown: {
      resourceCompatibility: { score: 8, max: 10, status: 'constrained' },
      timeFeasibility: { score: 10, max: 10, status: 'strong' },
    },
  });
  assert.equal(constrained.tier, 'workarounds');
  assert.equal(constrained.label, 'Needs workarounds');
  assert.ok(Number.isFinite(constrained.numericScore));

  // Unscored (not_provided)
  const notProvided = getFeasibilitySummary({
    scoreBreakdown: {
      resourceCompatibility: { score: 0, max: 0, status: 'not_provided' },
      timeFeasibility: { score: 0, max: 0, status: 'not_provided' },
    },
  });
  assert.deepEqual(notProvided, {
    tier: 'unscored',
    label: 'Setup not shared',
    numericScore: null,
  });

  // Offline (no scoreBreakdown at all)
  const offline = getFeasibilitySummary({ id: 'ux-product-design' });
  assert.deepEqual(offline, {
    tier: 'unscored',
    label: 'Setup not shared',
    numericScore: null,
  });
});

test('M4.3 engine: filterAndSortDirections uses real catalog ResourceProfile fields and sorts deterministically', () => {
  // Phone-friendly MUST use resourceProfile.requiresComputer === false (5/12 in DIRECTIONS_CATALOG)
  const phoneOnly = filterAndSortDirections(DIRECTIONS_CATALOG, { phoneFriendly: true });
  assert.equal(phoneOnly.totalCount, 12);
  assert.equal(phoneOnly.filteredCount, 5);
  assert.ok(phoneOnly.items.every((item) => item.resourceProfile.requiresComputer === false));

  // Free to start MUST use resourceProfile.freeEntryAvailable === true (12/12 in DIRECTIONS_CATALOG)
  const freeOnly = filterAndSortDirections(DIRECTIONS_CATALOG, { freeStart: true });
  assert.equal(freeOnly.filteredCount, 12);

  // Cluster filter + Hide contrasts
  const annotated = [
    {
      ...DIRECTIONS_CATALOG[0],
      fitScore: 40,
      isRejectedContrast: false,
      scoreBreakdown: {
        resourceCompatibility: { score: 4, max: 10, status: 'constrained' },
        timeFeasibility: { score: 4, max: 10, status: 'tight' },
      },
    },
    {
      ...DIRECTIONS_CATALOG[1],
      fitScore: 75,
      isRejectedContrast: false,
      scoreBreakdown: {
        resourceCompatibility: { score: 9, max: 10, status: 'compatible' },
        timeFeasibility: { score: 9, max: 10, status: 'strong' },
      },
    },
    {
      ...DIRECTIONS_CATALOG[8],
      fitScore: 0,
      isRejectedContrast: true,
      scoreBreakdown: {
        resourceCompatibility: { score: 10, max: 10, status: 'compatible' },
        timeFeasibility: { score: 10, max: 10, status: 'strong' },
      },
    },
  ];

  const hiddenContrasts = filterAndSortDirections(annotated, { hideContrasts: true });
  assert.equal(hiddenContrasts.filteredCount, 2);
  assert.ok(hiddenContrasts.items.every((item) => !item.isRejectedContrast));

  // Sort by highest fit
  const byFit = filterAndSortDirections(annotated, { sortBy: 'fit' });
  assert.deepEqual(
    byFit.items.map((item) => item.id),
    [DIRECTIONS_CATALOG[1].id, DIRECTIONS_CATALOG[0].id, DIRECTIONS_CATALOG[8].id]
  );

  // Sort by feasibility (online scored)
  const byFeasibility = filterAndSortDirections(annotated, { sortBy: 'feasibility' });
  assert.deepEqual(
    byFeasibility.items.map((item) => item.id),
    [DIRECTIONS_CATALOG[8].id, DIRECTIONS_CATALOG[1].id, DIRECTIONS_CATALOG[0].id]
  );

  // Sort by feasibility offline (no scoreBreakdown) prioritizes requiresComputer === false without NaN
  const offlineFeas = filterAndSortDirections(DIRECTIONS_CATALOG.slice(0, 4), {
    sortBy: 'feasibility',
  });
  assert.equal(offlineFeas.items[0].resourceProfile.requiresComputer, false);
  assert.equal(offlineFeas.items[1].resourceProfile.requiresComputer, false);

  // 0-match filter result
  const noMatches = filterAndSortDirections(DIRECTIONS_CATALOG, { cluster: 'nonexistent-cluster' });
  assert.equal(noMatches.filteredCount, 0);
  assert.equal(noMatches.totalCount, 12);

  // Prototype-safe cluster & origin label lookups
  assert.equal(formatClusterLabel('constructor'), 'Constructor');
  assert.equal(formatClusterLabel('__proto__'), '__proto__');
  assert.equal(getOriginLabel('constructor'), 'Baseline direction');
});

test('M4.3 engine: createDiscoveryCache slices Top 6 from All 12 with recomputed summary, invalidates on profile change, and never caches offline', () => {
  const cache = createDiscoveryCache();
  const draftA = createEmptyDraft();
  draftA.answers.interests = ['Science'];
  const sigA = computeProfileSignature(draftA);

  const all12Response = {
    mode: 'transparent-rules',
    disclaimer: 'Exploratory.',
    diversitySummary: {
      totalCandidatesEvaluated: 12,
      selectedCount: 12,
      distinctClustersRepresented: DIRECTIONS_CATALOG.map((d) => d.domainCluster),
      clusterCount: 12,
      note: 'Selected 12 directions spanning 12 distinct domain cluster(s).',
    },
    profileInsights: { explicitInterests: ['Science'] },
    directions: DIRECTIONS_CATALOG.map((d) => sanitizeDirectionForDisplay(d)),
  };

  cache.set(sigA, 12, all12Response);

  // Exact hit on 12
  const hit12 = cache.get(sigA, 12);
  assert.equal(hit12.directions.length, 12);
  assert.equal(hit12.diversitySummary.selectedCount, 12);

  // Slicing Top 6 from cached 12 MUST recompute diversitySummary (never say 12!)
  const sliced6 = cache.get(sigA, 6);
  assert.equal(sliced6.directions.length, 6);
  assert.equal(sliced6.diversitySummary.selectedCount, 6);
  assert.equal(sliced6.diversitySummary.clusterCount, 6);
  assert.equal(sliced6.diversitySummary.totalCandidatesEvaluated, 12);
  assert.match(sliced6.diversitySummary.note, /Selected 6 directions/);

  // Changing ANY profile field invalidates cache
  const draftB = structuredClone(draftA);
  draftB.answers.discoveryPrompt = 'No coding please';
  const sigB = computeProfileSignature(draftB);
  assert.equal(cache.get(sigB, 6), null);
  assert.equal(cache.get(sigA, 12), null, 'Prior profile cache entry should be cleared on profile switch');

  // Offline / local-fallback responses MUST NEVER be cached
  cache.set(sigB, 6, { ...all12Response, mode: 'local-fallback' });
  assert.equal(cache.get(sigB, 6), null);

  // Hybrid online mode IS cached and invalidate() clears it
  cache.set(sigB, 6, { ...all12Response, mode: 'hybrid', directions: all12Response.directions.slice(0, 6) });
  assert.equal(cache.get(sigB, 6)?.mode, 'hybrid');
  cache.invalidate();
  assert.equal(cache.get(sigB, 6), null);
});

test('M4.3 engine: buildFallbackProfileInsights stays honest offline (zero fabricated inferences/rejections/conflicts)', () => {
  const draft = createEmptyDraft();
  draft.answers.discoveryPrompt = 'I love biology and hate coding';
  draft.answers.interests = ['Design'];
  draft.answers.weeklyHours = '2';
  draft.answers.equipment = 'phone';
  draft.answers.budget = 'tight';
  draft.answers.limitations = 'Evening study only';

  const insights = buildFallbackProfileInsights(draft, {
    equipmentOptions: EQUIPMENT_OPTIONS,
    budgetOptions: BUDGET_OPTIONS,
  });

  assert.deepEqual(insights.explicitInterests, ['Design']);
  assert.deepEqual(insights.inferredThemes, []);
  assert.deepEqual(insights.rejectedThemes, []);
  assert.deepEqual(insights.conflicts, []);
  assert.equal(insights.activeConstraints.length, 4);
  assert.match(insights.summaryNote, /offline local preview/i);
  assert.match(insights.summaryNote, /backend service/i);
});

/* ============================================================================
 * M4.3 — Security Static XSS Audit & Zero M4.4 / M4.5 Leakage Gate
 * ========================================================================== */

test('M4.3 security: zero unsafe DOM HTML sinks in js/*.js and literal handling of XSS payloads', () => {
  const jsDir = path.join(PROJECT_ROOT, 'js');
  const jsFiles = fs.readdirSync(jsDir).filter((name) => name.endsWith('.js'));
  assert.ok(jsFiles.length >= 6);

  const forbiddenSinkRe = /\b(innerHTML|outerHTML|insertAdjacentHTML|document\.write)\b|\beval\s*\(/;
  for (const fileName of jsFiles) {
    const source = fs.readFileSync(path.join(jsDir, fileName), 'utf8');
    assert.equal(
      forbiddenSinkRe.test(source),
      false,
      `Unsafe DOM/eval sink found in js/${fileName}`
    );
  }

  // XSS payloads remain literal strings across storage & normalizer
  const xssPrompt = '<img src=x onerror="window.__xss=1"><script>alert(1)</script>';
  const storage = createMemoryStorage();
  const updated = updateDiscoveryPromptInDraft(createEmptyDraft(), xssPrompt, storage);
  const added = addInterestToDraft(updated.draft, '"><svg onload=alert(1)>', storage);
  const payload = buildProfilePayload(added.draft);
  assert.equal(payload.discoveryPrompt, xssPrompt);
  assert.equal(payload.interests[0], '"><svg onload=alert(1)>');
});

test('M4.3 scope gate: ZERO M4.4 shortlist/comparison or M4.5 experiment/reflection leakage', () => {
  const forbiddenFiles = [
    'js/discovery-storage.js',
    'js/comparison-model.js',
    'js/refinement-engine.js',
  ];
  for (const relPath of forbiddenFiles) {
    assert.equal(
      fs.existsSync(path.join(PROJECT_ROOT, relPath)),
      false,
      `Out-of-scope M4.4/M4.5 module must not exist in M4.3: ${relPath}`
    );
  }

  const filesToScan = [
    'index.html',
    'onboarding.html',
    'opportunities.html',
    ...fs
      .readdirSync(path.join(PROJECT_ROOT, 'js'))
      .filter((name) => name.endsWith('.js'))
      .map((name) => path.join('js', name)),
  ];

  const forbiddenPatterns = [
    /skinfo\.discovery\.shortlist/i,
    /skinfo\.discovery\.experiments/i,
    /skinfo\.discovery\.reflections/i,
    /\bprimaryFocusId\b/,
    /shortlist-panel/i,
    /comparison-panel/i,
    /experiment-workspace/i,
    /Add to shortlist/i,
    /Compare shortlisted/i,
    /Start experiment/i,
    /Log reflection/i,
    /Apply to profile/i,
  ];

  for (const relPath of filesToScan) {
    const content = fs.readFileSync(path.join(PROJECT_ROOT, relPath), 'utf8');
    for (const pattern of forbiddenPatterns) {
      assert.equal(
        pattern.test(content),
        false,
        `Out-of-scope M4.4/M4.5 pattern ${pattern} leaked into ${relPath}`
      );
    }
  }
});
