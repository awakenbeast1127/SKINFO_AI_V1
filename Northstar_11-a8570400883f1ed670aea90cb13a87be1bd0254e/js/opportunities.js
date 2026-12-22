import {
  BUDGET_OPTIONS,
  EQUIPMENT_OPTIONS,
  MAX_DISCOVERY_PROMPT_LENGTH,
  addInterestToDraft,
  buildProfilePayload,
  computeProfileSignature,
  createEmptyDraft,
  readProfileDraft,
  removeInterestFromDraft,
  updateDiscoveryPromptInDraft,
} from './profile-storage.js';
import { DIRECTIONS_CATALOG } from './opportunity-data.js';
import {
  buildFallbackProfileInsights,
  createDiscoveryCache,
  filterAndSortDirections,
  isValidDirection,
  normalizeDiscoveryResponse,
  selectLocalFallbackDirections,
} from './recommendation-engine.js';
import { discoverDirections, getHealth } from './api.js';
import {
  patchCardSelectionState,
  renderErrorBanner,
  renderExplorerControls,
  renderLoadingSkeletons,
  renderModeNotice,
  renderOpportunityGrid,
  renderProfileInsightsPanel,
  renderSelectionStatus,
  renderServiceStatus,
  renderSnapshotSection,
  renderStarterPrompts,
  updateErrorCountdownText,
} from './discovery-renderers.js';

const LEGACY_SELECTION_STORAGE_KEY = 'northstar.discovery.selection';
const SELECTION_STORAGE_KEY = 'skinfo.discovery.selection';
const DEFAULT_MAX_DIRECTIONS = 6;
const DISCOVERY_TIMEOUT_MS = 8000;
const HEALTH_TIMEOUT_MS = 4000;
const DEFAULT_RATE_LIMIT_SECONDS = 15;

// DOM references
const promptPanelBody = document.querySelector('#prompt-panel-body');
const promptToggleButton = document.querySelector('#prompt-toggle-button');
const promptForm = document.querySelector('#discovery-prompt-form');
const promptInput = document.querySelector('#discovery-prompt');
const promptCount = document.querySelector('#discovery-prompt-count');
const starterPromptChips = document.querySelector('#starter-prompt-chips');
const promptInlineNotice = document.querySelector('#prompt-inline-notice');
const storageWarning = document.querySelector('#storage-warning');
const updateDirectionsButton = document.querySelector('#update-directions-button');
const clearPromptButton = document.querySelector('#clear-prompt-button');

const insightsContent = document.querySelector('#insights-content');
const insightsModeBadge = document.querySelector('#insights-mode-badge');
const snapshotContainer = document.querySelector('#snapshot');

const serviceStatus = document.querySelector('#service-status');
const apiModeNotice = document.querySelector('#api-mode-notice');
const errorBanner = document.querySelector('#discovery-error-banner');
const errorAlert = document.querySelector('#discovery-error-alert');
const errorCountdown = document.querySelector('#discovery-error-countdown');
const errorActions = document.querySelector('#discovery-error-actions');
const explorerControls = document.querySelector('#explorer-controls');
const diversitySummaryElement = document.querySelector('#diversity-summary');
const filterCountStatus = document.querySelector('#filter-count-status');
const selectionStatus = document.querySelector('#selection-status');
const opportunityList = document.querySelector('#opportunity-list');

const catalogDirections = DIRECTIONS_CATALOG.filter(isValidDirection);
const catalogById = new Map(catalogDirections.map((item) => [item.id, item]));
const discoveryCache = createDiscoveryCache();
const prefersReducedMotion =
  typeof window !== 'undefined' &&
  typeof window.matchMedia === 'function' &&
  window.matchMedia('(prefers-reduced-motion: reduce)').matches;

const urlParams = new URLSearchParams(window.location.search);
const isQuickEntry = urlParams.get('entry') === 'quick';

const state = {
  draft: readProfileDraft(),
  loadState: 'loading',
  activeMode: 'transparent-rules',
  disclaimer: '',
  maxDirections: DEFAULT_MAX_DIRECTIONS,
  rawDirections: [],
  diversitySummary: null,
  profileInsights: null,
  filters: {
    cluster: 'all',
    phoneFriendly: false,
    freeStart: false,
    hideContrasts: false,
    sortBy: 'recommended',
  },
  selectedId: null,
  openDetailIds: new Set(),
  cardMap: new Map(),
  activeController: null,
  isFetching: false,
  retryCountdownSeconds: 0,
  retryTimerId: null,
  health: null,
};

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

/**
 * Validates persisted selection against the full 12-direction catalog so toggling
 * between Top 6 and All 12 or applying filters never wipes a valid selection.
 */
function readSelectedId() {
  const current = readSelectionRecord(SELECTION_STORAGE_KEY);
  const candidate = current ?? readSelectionRecord(LEGACY_SELECTION_STORAGE_KEY);
  if (!candidate) return null;
  if (!catalogById.has(candidate)) return null;
  if (!current) writeSelectedId(candidate);
  return candidate;
}

function writeSelectedId(id) {
  try {
    const storage = getSafeStorage();
    if (!storage) return { ok: false, reason: 'unavailable' };
    if (id) {
      storage.setItem(SELECTION_STORAGE_KEY, JSON.stringify({ opportunityId: id }));
    } else {
      storage.removeItem(SELECTION_STORAGE_KEY);
      storage.removeItem(LEGACY_SELECTION_STORAGE_KEY);
    }
    return { ok: true };
  } catch (error) {
    const reason = error?.name === 'QuotaExceededError' ? 'quota' : 'error';
    return { ok: false, reason };
  }
}

function handleStorageResult(saveResult) {
  if (!storageWarning) return;
  if (!saveResult || saveResult.ok) {
    storageWarning.hidden = true;
    storageWarning.textContent = '';
    return;
  }
  storageWarning.textContent =
    saveResult.reason === 'quota'
      ? 'Browser storage is full — your latest change is active for this visit but may not survive a refresh.'
      : 'Browser storage is restricted — your changes stay active for this visit only.';
  storageWarning.hidden = false;
}

function showPromptInlineNotice(message) {
  if (!promptInlineNotice) return;
  if (!message) {
    promptInlineNotice.hidden = true;
    promptInlineNotice.textContent = '';
    return;
  }
  promptInlineNotice.textContent = message;
  promptInlineNotice.hidden = false;
}

function updatePromptCounter() {
  if (!promptInput || !promptCount) return;
  const length = promptInput.value.length;
  promptCount.textContent = `${length} / ${MAX_DISCOVERY_PROMPT_LENGTH}`;
  promptCount.classList.toggle('is-near-limit', length >= MAX_DISCOVERY_PROMPT_LENGTH - 50);
}

function setPromptPanelExpanded(expanded) {
  if (!promptPanelBody || !promptToggleButton) return;
  promptPanelBody.hidden = !expanded;
  promptToggleButton.setAttribute('aria-expanded', String(expanded));
  promptToggleButton.textContent = expanded ? 'Hide prompt' : 'Edit prompt';
}

function focusPromptInput() {
  setPromptPanelExpanded(true);
  if (!promptInput) return;
  promptInput.scrollIntoView({
    behavior: prefersReducedMotion ? 'auto' : 'smooth',
    block: 'center',
  });
  promptInput.focus();
}

function clearRetryTimer() {
  if (state.retryTimerId !== null) {
    window.clearInterval(state.retryTimerId);
    state.retryTimerId = null;
  }
  state.retryCountdownSeconds = 0;
  syncSubmitButtonState();
}

function syncSubmitButtonState() {
  if (!updateDirectionsButton) return;
  if (state.retryCountdownSeconds > 0) {
    updateDirectionsButton.disabled = true;
    updateDirectionsButton.textContent = `Wait ${state.retryCountdownSeconds}s…`;
  } else if (state.isFetching) {
    updateDirectionsButton.disabled = true;
    updateDirectionsButton.textContent = 'Updating…';
  } else {
    updateDirectionsButton.disabled = false;
    updateDirectionsButton.textContent = 'Update directions';
  }
}

function getEffectiveDraft() {
  return state.draft ?? createEmptyDraft();
}

function getProfileInterestAndGoalLists(draft) {
  const answers = draft?.answers ?? {};
  const interests = [
    ...(Array.isArray(answers.interests) ? answers.interests : []),
    ...(Array.isArray(draft?.customInterests) ? draft.customInterests : []),
  ];
  const goals = [
    ...(Array.isArray(answers.goalTypes) ? answers.goalTypes : []),
    ...(typeof answers.goalOther === 'string' && answers.goalOther.trim()
      ? [answers.goalOther.trim()]
      : []),
  ];
  return { interests, goals };
}

function computeLocalFallbackResult(maxDirections) {
  const effectiveDraft = getEffectiveDraft();
  const { interests, goals } = getProfileInterestAndGoalLists(effectiveDraft);
  const fallback = selectLocalFallbackDirections(catalogDirections, interests, goals, {
    maxDirections,
  });
  const fallbackInsights = buildFallbackProfileInsights(effectiveDraft, {
    equipmentOptions: EQUIPMENT_OPTIONS,
    budgetOptions: BUDGET_OPTIONS,
  });
  return {
    mode: 'local-fallback',
    disclaimer: '',
    directions: fallback.directions,
    diversitySummary: fallback.diversitySummary,
    profileInsights: fallbackInsights,
  };
}

function renderDiversitySummary(summary) {
  if (!diversitySummaryElement) return;
  const note = typeof summary?.note === 'string' ? summary.note.trim() : '';
  if (!note) {
    diversitySummaryElement.textContent = '';
    diversitySummaryElement.hidden = true;
    return;
  }
  diversitySummaryElement.textContent = note;
  diversitySummaryElement.hidden = false;
}

function renderFilterCount(filteredCount, totalCount) {
  if (!filterCountStatus) return;
  if (totalCount === 0) {
    filterCountStatus.hidden = true;
    filterCountStatus.textContent = '';
    return;
  }
  const hasFilter =
    state.filters.cluster !== 'all' ||
    state.filters.phoneFriendly ||
    state.filters.freeStart ||
    state.filters.hideContrasts;
  if (!hasFilter && filteredCount === totalCount) {
    filterCountStatus.textContent = `Showing ${totalCount} direction${totalCount === 1 ? '' : 's'}.`;
  } else {
    filterCountStatus.textContent = `Showing ${filteredCount} of ${totalCount} directions.`;
  }
  filterCountStatus.hidden = false;
}

function getSelectedDirectionRecord(visibleDirections) {
  if (!state.selectedId) return { direction: null, isHiddenByView: false };
  const visible = visibleDirections.find((item) => item.id === state.selectedId);
  if (visible) return { direction: visible, isHiddenByView: false };
  const live = state.rawDirections.find((item) => item.id === state.selectedId);
  if (live) return { direction: live, isHiddenByView: true };
  const catalogItem = catalogById.get(state.selectedId);
  if (catalogItem) return { direction: catalogItem, isHiddenByView: true };
  return { direction: null, isHiddenByView: false };
}

function renderCurrentExplorerView() {
  const { items, totalCount, filteredCount, availableClusters } = filterAndSortDirections(
    state.rawDirections,
    state.filters
  );

  // If the previously selected cluster is no longer present in the new result set, reset it.
  if (
    state.filters.cluster !== 'all' &&
    !availableClusters.some((entry) => entry.id === state.filters.cluster)
  ) {
    state.filters.cluster = 'all';
    renderCurrentExplorerView();
    return;
  }

  renderExplorerControls(
    explorerControls,
    {
      maxDirections: state.maxDirections,
      ...state.filters,
      availableClusters,
      disabled: state.isFetching && state.rawDirections.length === 0,
    },
    {
      onLimitChange: handleLimitChange,
      onFilterChange: handleFilterChange,
      onSortChange: handleSortChange,
      onResetFilters: handleResetFilters,
    }
  );

  renderDiversitySummary(state.diversitySummary);
  renderFilterCount(filteredCount, totalCount);

  state.cardMap = renderOpportunityGrid(opportunityList, items, {
    totalUnfilteredCount: totalCount,
    selectedId: state.selectedId,
    activeMode: state.activeMode,
    loadState: state.loadState,
    openDetailIds: state.openDetailIds,
    onSelectToggle: handleSelectToggle,
    onDetailsToggle: handleDetailsToggle,
    onResetFilters: handleResetFilters,
  });

  const { direction: selectedDir, isHiddenByView } = getSelectedDirectionRecord(items);
  renderSelectionStatus(selectionStatus, selectedDir, {
    isHiddenByView,
    onClear: () => handleSelectToggle(null),
  });
}

function renderCurrentInsights() {
  const effectiveDraft = getEffectiveDraft();
  const explicitInterests = [
    ...(Array.isArray(effectiveDraft.answers?.interests) ? effectiveDraft.answers.interests : []),
    ...(Array.isArray(effectiveDraft.customInterests) ? effectiveDraft.customInterests : []),
  ];

  renderProfileInsightsPanel(insightsContent, insightsModeBadge, state.profileInsights, {
    mode: state.activeMode,
    explicitInterests,
    handlers: {
      onConfirmInferred: handleConfirmInferredTheme,
      onRejectInferred: handleRejectInferredTheme,
      onRemoveInterest: handleRemoveInterest,
      onFocusPrompt: focusPromptInput,
    },
  });
}

function renderCurrentSnapshot() {
  renderSnapshotSection(snapshotContainer, state.draft, {
    isQuickEntry,
    onFocusPrompt: focusPromptInput,
  });
}

function applyDiscoveryResult(normalized, { isFallback = false } = {}) {
  state.rawDirections = normalized.directions;
  state.activeMode = isFallback ? 'local-fallback' : (normalized.mode ?? 'transparent-rules');
  state.disclaimer = normalized.disclaimer ?? '';
  state.diversitySummary = normalized.diversitySummary ?? null;
  state.profileInsights =
    normalized.profileInsights ??
    buildFallbackProfileInsights(getEffectiveDraft(), {
      equipmentOptions: EQUIPMENT_OPTIONS,
      budgetOptions: BUDGET_OPTIONS,
    });
  state.loadState = isFallback ? 'offline_fallback' : 'ready';

  renderModeNotice(apiModeNotice, state.activeMode, state.disclaimer);
  renderCurrentInsights();
  renderCurrentExplorerView();
}

function startRateLimitCooldown(seconds, apiError) {
  clearRetryTimer();
  const initialSeconds =
    Number.isFinite(seconds) && seconds > 0
      ? Math.ceil(seconds)
      : DEFAULT_RATE_LIMIT_SECONDS;

  state.retryCountdownSeconds = initialSeconds;
  state.loadState = 'rate_limited';
  syncSubmitButtonState();

  renderServiceStatus(serviceStatus, { ok: true, isRateLimited: true });

  const requestRef = apiError?.requestId ? ` (Ref: ${apiError.requestId})` : '';
  const alertMessage = `Too many refresh requests right now. Your current directions are preserved — please wait before refreshing again.${requestRef}`;

  renderErrorBanner(
    errorBanner,
    errorAlert,
    errorCountdown,
    errorActions,
    {
      kind: 'rate-limit',
      alertMessage,
      countdownText: `You can refresh again in ${state.retryCountdownSeconds}s.`,
      retryLabel: 'Retry now',
      retryDisabled: true,
      dismissible: false,
    },
    {
      onRetry: () => {
        if (state.retryCountdownSeconds > 0) return;
        void loadDiscoveryDirections({ forceRefresh: true });
      },
    }
  );

  state.retryTimerId = window.setInterval(() => {
    state.retryCountdownSeconds = Math.max(0, state.retryCountdownSeconds - 1);
    updateErrorCountdownText(errorCountdown, errorActions, state.retryCountdownSeconds);
    syncSubmitButtonState();
    if (state.retryCountdownSeconds <= 0) {
      clearRetryTimer();
    }
  }, 1000);
}

function showValidationError(apiError) {
  clearRetryTimer();
  state.loadState = 'validation_error';

  const requestRef = apiError?.requestId ? ` (Ref: ${apiError.requestId})` : '';
  const safeMessage =
    typeof apiError?.message === 'string' && apiError.message.trim()
      ? apiError.message.trim()
      : 'Some profile fields could not be validated. Please review your wording and try again.';

  renderErrorBanner(
    errorBanner,
    errorAlert,
    errorCountdown,
    errorActions,
    {
      kind: 'validation',
      alertMessage: `${safeMessage}${requestRef}`,
      showRetry: true,
      retryLabel: 'Try again',
      retryDisabled: false,
      dismissible: true,
    },
    {
      onRetry: () => void loadDiscoveryDirections({ forceRefresh: true }),
      onDismiss: () => renderErrorBanner(errorBanner, errorAlert, errorCountdown, errorActions, null),
    }
  );
}

function transitionToOfflineFallback() {
  clearRetryTimer();
  const fallback = computeLocalFallbackResult(state.maxDirections);
  applyDiscoveryResult(fallback, { isFallback: true });
  renderServiceStatus(serviceStatus, { ok: false });

  renderErrorBanner(
    errorBanner,
    errorAlert,
    errorCountdown,
    errorActions,
    {
      kind: 'offline',
      alertMessage:
        'Could not reach the Skinfo AI backend right now. Showing local catalog directions ranked in your browser.',
      showRetry: true,
      retryLabel: 'Retry backend',
      retryDisabled: false,
      dismissible: true,
    },
    {
      onRetry: () => {
        void Promise.allSettled([
          loadBackendHealth(),
          loadDiscoveryDirections({ forceRefresh: true }),
        ]);
      },
      onDismiss: () => renderErrorBanner(errorBanner, errorAlert, errorCountdown, errorActions, null),
    }
  );
}

async function loadBackendHealth() {
  try {
    const status = await getHealth({ timeoutMs: HEALTH_TIMEOUT_MS });
    state.health = {
      ok: status?.status === 'ok',
      researchConfigured: Boolean(status?.researchConfigured),
      mode: status?.mode ?? 'transparent-rules',
    };
    if (state.loadState !== 'rate_limited') {
      renderServiceStatus(serviceStatus, state.health);
    }
  } catch (error) {
    console.warn('Skinfo AI health check failed; continuing independently.', error);
    state.health = { ok: false };
    if (state.loadState !== 'rate_limited') {
      renderServiceStatus(serviceStatus, state.health);
    }
  }
}

async function loadDiscoveryDirections({ forceRefresh = false } = {}) {
  const effectiveDraft = getEffectiveDraft();
  const profileSig = computeProfileSignature(effectiveDraft);

  if (!forceRefresh) {
    const cached = discoveryCache.get(profileSig, state.maxDirections);
    if (cached) {
      if (state.activeController) {
        state.activeController.abort();
        state.activeController = null;
      }
      state.isFetching = false;
      clearRetryTimer();
      renderErrorBanner(errorBanner, errorAlert, errorCountdown, errorActions, null);
      applyDiscoveryResult(cached, { isFallback: false });
      return;
    }
  }

  // Cancel any superseded in-flight discovery request.
  if (state.activeController) {
    state.activeController.abort();
  }
  const controller = new AbortController();
  state.activeController = controller;
  state.isFetching = true;
  syncSubmitButtonState();

  if (state.rawDirections.length === 0) {
    state.loadState = 'loading';
    renderLoadingSkeletons(opportunityList, state.maxDirections);
  } else {
    opportunityList?.setAttribute('aria-busy', 'true');
  }

  try {
    const profilePayload = buildProfilePayload(effectiveDraft);
    const result = await discoverDirections(profilePayload, {
      maxDirections: state.maxDirections,
      signal: controller.signal,
      timeoutMs: DISCOVERY_TIMEOUT_MS,
    });

    if (controller.signal.aborted || state.activeController !== controller) {
      return;
    }

    const normalized = normalizeDiscoveryResponse(result);
    discoveryCache.set(profileSig, state.maxDirections, normalized);

    clearRetryTimer();
    renderErrorBanner(errorBanner, errorAlert, errorCountdown, errorActions, null);
    applyDiscoveryResult(normalized, { isFallback: false });

    if (state.health?.ok) {
      renderServiceStatus(serviceStatus, state.health);
    }
  } catch (error) {
    // Ignore superseded caller aborts cleanly — never flash errors or switch to offline fallback.
    if (error?.isAbort && !error?.isTimeout) {
      return;
    }
    if (state.activeController !== controller) {
      return;
    }

    if (error?.isRateLimit) {
      startRateLimitCooldown(error.retryAfterSeconds, error);
      opportunityList?.setAttribute('aria-busy', 'false');
      if (state.rawDirections.length === 0) {
        renderCurrentExplorerView();
      }
      return;
    }

    if (error?.isValidationError) {
      showValidationError(error);
      opportunityList?.setAttribute('aria-busy', 'false');
      if (state.rawDirections.length === 0) {
        renderCurrentExplorerView();
      }
      return;
    }

    console.warn(
      'Skinfo AI discovery API unavailable; using local catalog fallback instead.',
      error
    );
    transitionToOfflineFallback();
  } finally {
    if (state.activeController === controller) {
      state.activeController = null;
      state.isFetching = false;
      syncSubmitButtonState();
    }
  }
}

// =========================================
// INTERACTION HANDLERS
// =========================================

function handleSelectToggle(id) {
  const nextId = id && id !== state.selectedId ? id : null;
  state.selectedId = nextId;
  const saveResult = writeSelectedId(nextId);
  handleStorageResult(saveResult);

  // In-place DOM patch preserves open <details> and keyboard focus.
  patchCardSelectionState(state.cardMap, state.selectedId);

  const visibleItems = filterAndSortDirections(state.rawDirections, state.filters).items;
  const { direction: selectedDir, isHiddenByView } = getSelectedDirectionRecord(visibleItems);
  renderSelectionStatus(selectionStatus, selectedDir, {
    isHiddenByView,
    onClear: () => handleSelectToggle(null),
  });
}

function handleDetailsToggle(id, isOpen) {
  if (!id) return;
  if (isOpen) {
    state.openDetailIds.add(id);
  } else {
    state.openDetailIds.delete(id);
  }
}

function handleLimitChange(nextMax) {
  const clamped = nextMax === 12 ? 12 : 6;
  if (clamped === state.maxDirections) return;
  state.maxDirections = clamped;

  if (state.activeMode === 'local-fallback') {
    if (state.activeController) {
      state.activeController.abort();
      state.activeController = null;
    }
    state.isFetching = false;
    syncSubmitButtonState();
    const fallback = computeLocalFallbackResult(state.maxDirections);
    applyDiscoveryResult(fallback, { isFallback: true });
    return;
  }

  void loadDiscoveryDirections({ forceRefresh: false });
}

function handleFilterChange(patch) {
  Object.assign(state.filters, patch);
  renderCurrentExplorerView();
}

function handleSortChange(sortBy) {
  state.filters.sortBy = sortBy;
  renderCurrentExplorerView();
}

function handleResetFilters() {
  state.filters = {
    cluster: 'all',
    phoneFriendly: false,
    freeStart: false,
    hideContrasts: false,
    sortBy: 'recommended',
  };
  renderCurrentExplorerView();
}

function commitDraftUpdate(nextDraft, saveResult, { refreshDiscovery = true } = {}) {
  state.draft = nextDraft;
  handleStorageResult(saveResult);
  if (promptInput) {
    promptInput.value = state.draft?.answers?.discoveryPrompt ?? '';
    updatePromptCounter();
  }
  renderCurrentSnapshot();
  discoveryCache.invalidate();
  if (refreshDiscovery) {
    void loadDiscoveryDirections({ forceRefresh: true });
  }
}

function handleConfirmInferredTheme(theme) {
  showPromptInlineNotice('');
  const result = addInterestToDraft(getEffectiveDraft(), theme);
  if (!result.added) {
    if (result.reason === 'limit_reached') {
      showPromptInlineNotice(
        'You have reached the 30-interest limit. Remove an interest before confirming another.'
      );
    }
    return;
  }
  commitDraftUpdate(result.draft, result.saveResult);
}

function handleRemoveInterest(interestName) {
  showPromptInlineNotice('');
  const result = removeInterestFromDraft(getEffectiveDraft(), interestName);
  if (!result.removed) return;
  commitDraftUpdate(result.draft, result.saveResult);
}

function handleRejectInferredTheme(theme) {
  const cleanTheme = String(theme ?? '').trim();
  if (!cleanTheme) return;

  const currentPrompt = String(getEffectiveDraft().answers?.discoveryPrompt ?? '').trim();
  const rejectionClause = `Not interested in ${cleanTheme}.`;
  const combined = currentPrompt ? `${currentPrompt} ${rejectionClause}` : rejectionClause;

  // Non-destructive 1,000-character guard: never silently truncate existing user prose.
  if (combined.length > MAX_DISCOVERY_PROMPT_LENGTH) {
    showPromptInlineNotice(
      `Your prompt is near the ${MAX_DISCOVERY_PROMPT_LENGTH}-character limit, so we did not overwrite it. Edit your prompt above to note that you want to skip "${cleanTheme}".`
    );
    focusPromptInput();
    return;
  }

  showPromptInlineNotice('');
  const result = updateDiscoveryPromptInDraft(getEffectiveDraft(), combined);
  commitDraftUpdate(result.draft, result.saveResult);
}

function handlePromptSubmit(event) {
  event?.preventDefault();
  if (state.retryCountdownSeconds > 0 || !promptInput) return;

  showPromptInlineNotice('');
  const rawText = promptInput.value;
  const result = updateDiscoveryPromptInDraft(getEffectiveDraft(), rawText);
  if (result.clamped) {
    showPromptInlineNotice(
      `Prompt was trimmed to the ${MAX_DISCOVERY_PROMPT_LENGTH}-character limit.`
    );
  }
  commitDraftUpdate(result.draft, result.saveResult);
}

function handleClearPrompt() {
  if (!promptInput) return;
  showPromptInlineNotice('');
  promptInput.value = '';
  updatePromptCounter();
  const result = updateDiscoveryPromptInDraft(getEffectiveDraft(), '');
  commitDraftUpdate(result.draft, result.saveResult);
  promptInput.focus();
}

// =========================================
// INITIALIZATION
// =========================================

function initPromptPanel() {
  renderStarterPrompts(starterPromptChips, {
    onSelect: (starter) => {
      if (!promptInput) return;
      showPromptInlineNotice('');
      promptInput.value = starter;
      updatePromptCounter();
      promptInput.focus();
    },
  });

  const savedPrompt = state.draft?.answers?.discoveryPrompt ?? '';
  if (promptInput) {
    promptInput.value = savedPrompt;
    updatePromptCounter();
    promptInput.addEventListener('input', () => {
      updatePromptCounter();
      showPromptInlineNotice('');
    });
    promptInput.addEventListener('keydown', (event) => {
      if ((event.ctrlKey || event.metaKey) && event.key === 'Enter') {
        event.preventDefault();
        handlePromptSubmit();
      }
    });
  }

  promptForm?.addEventListener('submit', handlePromptSubmit);
  clearPromptButton?.addEventListener('click', handleClearPrompt);
  promptToggleButton?.addEventListener('click', () => {
    const isExpanded = promptToggleButton.getAttribute('aria-expanded') === 'true';
    setPromptPanelExpanded(!isExpanded);
  });

  const hasSavedProfileSignals = Boolean(
    state.draft &&
      ((state.draft.answers?.interests?.length ?? 0) > 0 ||
        (state.draft.answers?.goalTypes?.length ?? 0) > 0 ||
        Boolean(state.draft.answers?.weeklyHours))
  );
  const shouldStartExpanded = isQuickEntry || !hasSavedProfileSignals || Boolean(savedPrompt.trim());
  setPromptPanelExpanded(shouldStartExpanded);

  if (isQuickEntry && promptInput) {
    promptInput.focus();
  }
}

state.selectedId = readSelectedId();
initPromptPanel();
renderCurrentSnapshot();
renderCurrentInsights();
renderServiceStatus(serviceStatus, { loading: true });
renderSelectionStatus(
  selectionStatus,
  state.selectedId ? catalogById.get(state.selectedId) ?? null : null,
  {
    onClear: () => handleSelectToggle(null),
  }
);

window.addEventListener('pagehide', clearRetryTimer);

void Promise.allSettled([loadBackendHealth(), loadDiscoveryDirections({ forceRefresh: false })]);
