import assert from 'node:assert/strict';
import test from 'node:test';

import {
  LEGACY_PROFILE_STORAGE_KEY,
  PROFILE_STORAGE_KEY,
  clearProfileDraft,
  createEmptyDraft,
  readProfileDraft,
  saveProfileDraft,
} from '../js/profile-storage.js';
import {
  formatClusterLabel,
  formatScoreDimensionLine,
  getOriginLabel,
  isValidDirection,
  normalizeDiscoveryResponse,
  rankOpportunities,
  sanitizeDirectionForDisplay,
  selectLocalFallbackDirections,
} from '../js/recommendation-engine.js';
import { DIRECTIONS_CATALOG, SAMPLE_OPPORTUNITIES } from '../js/opportunity-data.js';
import {
  discoverDirections,
  evaluateEvidence,
  getHealth,
  getRecommendations,
  searchResearch,
} from '../js/api.js';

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
