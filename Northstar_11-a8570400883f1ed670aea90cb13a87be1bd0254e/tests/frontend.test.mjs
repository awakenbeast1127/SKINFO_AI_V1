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
import { rankOpportunities } from '../js/recommendation-engine.js';
import {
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
