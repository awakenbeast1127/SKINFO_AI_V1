/**
 * Skinfo AI Recommendation Engine, Response Normalizer,
 * Rejection-Safe Selectors, Explorer Filter/Sort & Discovery Cache.
 *
 * Pure ES module (zero DOM dependencies, Map-based lookups to avoid
 * prototype-pollution hazards).
 */

const CLUSTER_LABELS = new Map([
  ['ai-workflows', 'AI & Workflows'],
  ['creator-media', 'Creator Media'],
  ['entrepreneurship', 'Entrepreneurship'],
  ['design-ux', 'Design & UX'],
  ['finance-analytics', 'Finance & Analytics'],
  ['science-research', 'Science & Research'],
  ['psychology-people', 'Behaviour & Research'],
  ['writing-comms', 'Writing & Comms'],
  ['software-building', 'Software Building'],
  ['community-media', 'Community & Media'],
  ['operations-impact', 'Operations & Impact'],
  ['service-business', 'Service Business'],
]);

const ORIGIN_LABELS = new Map([
  ['curated_baseline', 'Curated baseline'],
  ['local_catalog_fallback', 'Local baseline'],
]);

const SUPPORTED_ONLINE_MODES = new Set([
  'transparent-rules',
  'hybrid',
  'llm-assisted',
]);

const MODE_METADATA = new Map([
  [
    'transparent-rules',
    {
      title: 'Skinfo AI discovery — deterministic rules mode',
      defaultBody:
        'Directions are exploratory options grounded in your profile and a curated baseline catalog — not career verdicts, proven skill assessments, or verified market forecasts.',
    },
  ],
  [
    'hybrid',
    {
      title: 'Skinfo AI discovery — validated hybrid analysis',
      defaultBody:
        'Directions combine deterministic scoring with validated hybrid profile analysis — exploratory options only, not career verdicts, proven skill assessments, or verified market forecasts.',
    },
  ],
  [
    'llm-assisted',
    {
      title: 'Skinfo AI discovery — LLM-assisted analysis',
      defaultBody:
        'Directions are exploratory suggestions with LLM-assisted explanations, not guarantees. Market research and source verification are not included.',
    },
  ],
  [
    'local-fallback',
    {
      title: 'Local catalog preview — offline browser fallback',
      defaultBody:
        'Curated baseline directions are ranked in your browser because the backend API is unreachable.',
    },
  ],
]);

const REQUIRED_TEXT_FIELDS = ['id', 'title', 'description', 'whyExplore', 'experiment'];
const REQUIRED_LIST_FIELDS = ['skills', 'paths', 'interestTags'];
const FEASIBILITY_RATIO_THRESHOLD = 0.7;

export const NEUTRAL_CONTRAST_EXPERIMENT_FALLBACK =
  'Reflect briefly on why this baseline direction is excluded from your current preferences, and use it only as a neutral point of contrast against directions you want to explore.';

function isPlainObject(value) {
  return Boolean(value) && typeof value === 'object' && !Array.isArray(value);
}

function cleanString(value) {
  return typeof value === 'string' ? value.trim() : '';
}

function cleanStringList(value) {
  if (!Array.isArray(value)) return [];
  return value
    .filter((item) => typeof item === 'string')
    .map((item) => item.trim())
    .filter(Boolean);
}

function normalizeClusterKey(cluster) {
  return typeof cluster === 'string' ? cluster.trim().toLowerCase() : '';
}

function dedupeCaseInsensitive(items) {
  const seen = new Set();
  const result = [];
  for (const item of items) {
    const key = item.toLowerCase();
    if (!seen.has(key)) {
      seen.add(key);
      result.push(item);
    }
  }
  return result;
}

function parseWeeklyHours(value) {
  if (typeof value === 'number') {
    return Number.isInteger(value) && value >= 1 && value <= 168 ? value : null;
  }
  if (typeof value !== 'string') return null;
  const trimmed = value.trim();
  if (!/^\d+$/.test(trimmed)) return null;
  const parsed = Number.parseInt(trimmed, 10);
  return Number.isInteger(parsed) && parsed >= 1 && parsed <= 168 ? parsed : null;
}

function readOptionLabel(optionsMap, key) {
  if (!isPlainObject(optionsMap) || !key) return '';
  if (!Object.prototype.hasOwnProperty.call(optionsMap, key)) return '';
  return cleanString(optionsMap[key]);
}

function sanitizeExtractedThemeList(list, defaultSource) {
  if (!Array.isArray(list)) return [];
  const result = [];
  for (const entry of list) {
    if (!isPlainObject(entry)) continue;
    const theme = cleanString(entry.theme);
    if (!theme) continue;
    result.push({
      theme,
      source: cleanString(entry.source) || defaultSource,
      matchedCues: cleanStringList(entry.matchedCues),
      note: cleanString(entry.note),
    });
  }
  return result;
}

function sanitizeRejectedThemeList(list) {
  if (!Array.isArray(list)) return [];
  const result = [];
  for (const entry of list) {
    if (!isPlainObject(entry)) continue;
    const theme = cleanString(entry.theme);
    if (!theme) continue;
    result.push({
      theme,
      scope: entry.scope === 'activity' ? 'activity' : 'field',
      matchedCues: cleanStringList(entry.matchedCues),
      note: cleanString(entry.note),
    });
  }
  return result;
}

function sanitizeConflictList(list) {
  if (!Array.isArray(list)) return [];
  const result = [];
  for (const entry of list) {
    if (!isPlainObject(entry)) continue;
    const topic = cleanString(entry.topic);
    const summary = cleanString(entry.summary);
    if (!topic && !summary) continue;
    result.push({
      conflictId: cleanString(entry.conflictId),
      kind: cleanString(entry.kind),
      topic,
      summary,
      clarificationQuestion: cleanString(entry.clarificationQuestion),
    });
  }
  return result;
}

function sanitizeConstraintList(list) {
  if (!Array.isArray(list)) return [];
  const result = [];
  for (const entry of list) {
    if (!isPlainObject(entry)) continue;
    const label = cleanString(entry.label);
    if (!label) continue;
    result.push({
      kind: cleanString(entry.kind),
      level: cleanString(entry.level) || 'noted',
      label,
      detail: cleanString(entry.detail),
    });
  }
  return result;
}

function sanitizeMissingSignalList(list) {
  if (!Array.isArray(list)) return [];
  const result = [];
  for (const entry of list) {
    if (!isPlainObject(entry)) continue;
    const label = cleanString(entry.label);
    if (!label) continue;
    result.push({
      field: cleanString(entry.field),
      label,
      detail: cleanString(entry.detail),
    });
  }
  return result;
}

function sanitizeProfileInsights(raw) {
  if (!isPlainObject(raw)) return null;
  return {
    explicitInterests: cleanStringList(raw.explicitInterests),
    inferredThemes: sanitizeExtractedThemeList(raw.inferredThemes, 'inferred_natural_language'),
    extractedThemes: sanitizeExtractedThemeList(raw.extractedThemes, 'inferred_natural_language'),
    rejectedThemes: sanitizeRejectedThemeList(raw.rejectedThemes),
    conflicts: sanitizeConflictList(raw.conflicts),
    activeConstraints: sanitizeConstraintList(raw.activeConstraints),
    missingSignals: sanitizeMissingSignalList(raw.missingSignals),
    summaryNote: cleanString(raw.summaryNote),
  };
}

function cloneCachedResponse(entry) {
  return {
    ...entry,
    directions: [...entry.directions],
    diversitySummary: isPlainObject(entry.diversitySummary)
      ? {
          ...entry.diversitySummary,
          distinctClustersRepresented: Array.isArray(
            entry.diversitySummary.distinctClustersRepresented
          )
            ? [...entry.diversitySummary.distinctClustersRepresented]
            : [],
        }
      : null,
  };
}

function buildDiversitySummaryForSlice(slicedDirections, originalSummary, cachedDirectionsCount) {
  const rawTotal = originalSummary?.totalCandidatesEvaluated;
  const totalCandidatesEvaluated =
    Number.isFinite(rawTotal) && rawTotal >= slicedDirections.length
      ? rawTotal
      : Math.max(cachedDirectionsCount, slicedDirections.length);

  if (slicedDirections.length === 0) {
    return {
      totalCandidatesEvaluated,
      selectedCount: 0,
      distinctClustersRepresented: [],
      clusterCount: 0,
      note: 'No candidate directions were available.',
    };
  }

  const distinctClustersRepresented = [];
  const seenClusters = new Set();
  for (const item of slicedDirections) {
    const cluster = String(item?.domainCluster || item?.id || '').trim();
    if (cluster && !seenClusters.has(cluster)) {
      seenClusters.add(cluster);
      distinctClustersRepresented.push(cluster);
    }
  }

  return {
    totalCandidatesEvaluated,
    selectedCount: slicedDirections.length,
    distinctClustersRepresented,
    clusterCount: distinctClustersRepresented.length,
    note:
      `Selected ${slicedDirections.length} directions spanning ` +
      `${distinctClustersRepresented.length} distinct domain cluster(s) ` +
      'to keep exploration open rather than prematurely assigning a single label.',
  };
}

export function isValidDirection(item) {
  if (!isPlainObject(item)) return false;
  return (
    REQUIRED_TEXT_FIELDS.every(
      (field) => typeof item[field] === 'string' && item[field].trim() !== ''
    ) &&
    REQUIRED_LIST_FIELDS.every((field) => Array.isArray(item[field]))
  );
}

export function sanitizeDirectionForDisplay(item) {
  const adapted = cleanString(item.adaptedExperiment);
  const sanitized = {
    ...item,
    adaptedExperiment: adapted || null,
    isRejectedContrast: Boolean(item.isRejectedContrast),
    hasProfileConflict: Boolean(item.hasProfileConflict),
    skills: cleanStringList(item.skills),
    paths: cleanStringList(item.paths),
    interestTags: cleanStringList(item.interestTags),
    matchedInterests: cleanStringList(item.matchedInterests),
    matchedGoals: cleanStringList(item.matchedGoals),
    knownSkills: cleanStringList(item.knownSkills),
    skillGaps: cleanStringList(item.skillGaps),
    nextExplorationSteps: cleanStringList(item.nextExplorationSteps),
    uncertainties: cleanStringList(item.uncertainties),
  };

  if (isPlainObject(item.resourceProfile)) {
    sanitized.resourceProfile = {
      requiresComputer: Boolean(item.resourceProfile.requiresComputer),
      freeEntryAvailable: Boolean(item.resourceProfile.freeEntryAvailable),
    };
  } else {
    sanitized.resourceProfile = null;
  }

  if (isPlainObject(item.analysis)) {
    sanitized.analysis = {
      summary: cleanString(item.analysis.summary),
      strengths: cleanStringList(item.analysis.strengths),
      nextSteps: cleanStringList(item.analysis.nextSteps),
      caveat: cleanString(item.analysis.caveat),
    };
  } else {
    sanitized.analysis = null;
  }

  return sanitized;
}

export function normalizeDiscoveryResponse(result) {
  if (!result || typeof result !== 'object' || !Array.isArray(result.directions)) {
    throw new Error('Discovery API returned an invalid response');
  }

  const profileInsights = sanitizeProfileInsights(result.profileInsights);

  if (result.directions.length === 0) {
    return {
      mode: result.mode,
      disclaimer: result.disclaimer,
      diversitySummary: result.diversitySummary ?? null,
      profileInsights,
      directions: [],
    };
  }

  const validDirections = result.directions
    .filter(isValidDirection)
    .map(sanitizeDirectionForDisplay);

  if (validDirections.length === 0) {
    throw new Error('Discovery API returned no valid direction records');
  }

  return {
    mode: result.mode,
    disclaimer: result.disclaimer,
    diversitySummary: result.diversitySummary ?? null,
    profileInsights,
    directions: validDirections,
  };
}

export function isSupportedOnlineMode(mode) {
  return typeof mode === 'string' && SUPPORTED_ONLINE_MODES.has(mode);
}

export function getModeMetadata(mode, disclaimer) {
  const resolvedMode =
    typeof mode === 'string' && MODE_METADATA.has(mode) ? mode : 'local-fallback';
  const entry = MODE_METADATA.get(resolvedMode);
  const cleanDisclaimer = cleanString(disclaimer);

  return {
    mode: resolvedMode,
    isApiActive: isSupportedOnlineMode(resolvedMode),
    title: entry.title,
    body: cleanDisclaimer || entry.defaultBody,
  };
}

export function isRejectedContrastDirection(direction) {
  return Boolean(direction?.isRejectedContrast);
}

export function resolveDirectionExperiment(direction) {
  const rawExperiment = cleanString(direction?.experiment);
  const adapted = cleanString(direction?.adaptedExperiment);
  const isContrast = isRejectedContrastDirection(direction);

  if (isContrast) {
    return {
      text: adapted || NEUTRAL_CONTRAST_EXPERIMENT_FALLBACK,
      isAdapted: false,
      isContrast: true,
    };
  }

  const text = adapted || rawExperiment;
  const isAdapted = Boolean(adapted) && adapted !== rawExperiment;

  return {
    text,
    isAdapted,
    isContrast: false,
  };
}

export function resolveDirectionNextSteps(direction, options = {}) {
  const resolvedMode =
    typeof options === 'string'
      ? options.trim()
      : typeof options?.mode === 'string'
        ? options.mode.trim()
        : '';

  const isContrast = isRejectedContrastDirection(direction);
  const hasAnalysis = isPlainObject(direction?.analysis);

  // Rule A: Rejected contrasts NEVER expose raw catalog nextExplorationSteps in any mode.
  if (isContrast) {
    if (resolvedMode === 'local-fallback' || !hasAnalysis) {
      return { steps: [], source: 'none' };
    }
    const analysisSteps = cleanStringList(direction.analysis.nextSteps);
    return {
      steps: analysisSteps,
      source: analysisSteps.length > 0 ? 'analysis' : 'none',
    };
  }

  // Rule B: Catalog nextExplorationSteps are permitted ONLY in explicit 'local-fallback' mode.
  if (resolvedMode === 'local-fallback') {
    if (hasAnalysis) {
      const analysisSteps = cleanStringList(direction.analysis.nextSteps);
      if (analysisSteps.length > 0) {
        return { steps: analysisSteps, source: 'analysis' };
      }
    }
    const catalogSteps = cleanStringList(direction?.nextExplorationSteps);
    return {
      steps: catalogSteps,
      source: catalogSteps.length > 0 ? 'catalog' : 'none',
    };
  }

  // Online modes ('transparent-rules', 'hybrid', 'llm-assisted') and fail-closed default
  // when mode is omitted or unknown: use analysis.nextSteps ONLY when analysis is present.
  if (hasAnalysis) {
    const analysisSteps = cleanStringList(direction.analysis.nextSteps);
    return {
      steps: analysisSteps,
      source: analysisSteps.length > 0 ? 'analysis' : 'none',
    };
  }

  return { steps: [], source: 'none' };
}

export function getFeasibilitySummary(direction) {
  const breakdown = isPlainObject(direction?.scoreBreakdown) ? direction.scoreBreakdown : null;
  if (!breakdown) {
    return {
      tier: 'unscored',
      label: 'Setup not shared',
      numericScore: null,
    };
  }

  const candidates = [breakdown.resourceCompatibility, breakdown.timeFeasibility];
  const scoredDims = [];

  for (const dim of candidates) {
    if (!isPlainObject(dim)) continue;
    if (dim.status === 'not_provided') continue;
    if (!Number.isFinite(dim.score) || !Number.isFinite(dim.max) || dim.max <= 0) continue;
    scoredDims.push(dim);
  }

  if (scoredDims.length === 0) {
    return {
      tier: 'unscored',
      label: 'Setup not shared',
      numericScore: null,
    };
  }

  let earned = 0;
  let possible = 0;
  let hasConstrainedOrTight = false;

  for (const dim of scoredDims) {
    const clampedScore = Math.min(dim.max, Math.max(0, dim.score));
    earned += clampedScore;
    possible += dim.max;
    if (dim.status === 'constrained' || dim.status === 'tight') {
      hasConstrainedOrTight = true;
    }
  }

  const ratio = possible > 0 ? earned / possible : 0;

  if (hasConstrainedOrTight || ratio + 1e-9 < FEASIBILITY_RATIO_THRESHOLD) {
    return {
      tier: 'workarounds',
      label: 'Needs workarounds',
      numericScore: ratio,
    };
  }

  return {
    tier: 'fits',
    label: 'Fits your setup',
    numericScore: ratio,
  };
}

export function filterAndSortDirections(
  directions,
  {
    cluster = 'all',
    phoneFriendly = false,
    freeStart = false,
    hideContrasts = false,
    sortBy = 'recommended',
  } = {}
) {
  const source = Array.isArray(directions) ? directions : [];

  const clusterMap = new Map();
  for (const item of source) {
    const normalized = normalizeClusterKey(item?.domainCluster);
    if (normalized && !clusterMap.has(normalized)) {
      clusterMap.set(normalized, {
        id: normalized,
        label: formatClusterLabel(normalized),
      });
    }
  }
  const availableClusters = Array.from(clusterMap.values());

  const targetCluster = normalizeClusterKey(cluster) || 'all';

  const indexed = [];
  for (let index = 0; index < source.length; index += 1) {
    const item = source[index];
    if (targetCluster !== 'all' && normalizeClusterKey(item?.domainCluster) !== targetCluster) {
      continue;
    }
    if (phoneFriendly && item?.resourceProfile?.requiresComputer !== false) {
      continue;
    }
    if (freeStart && item?.resourceProfile?.freeEntryAvailable !== true) {
      continue;
    }
    if (hideContrasts && isRejectedContrastDirection(item)) {
      continue;
    }
    indexed.push({
      item,
      index,
      feasibility: sortBy === 'feasibility' ? getFeasibilitySummary(item) : null,
    });
  }

  if (sortBy === 'fit') {
    indexed.sort((a, b) => {
      const aHasFit = Number.isFinite(a.item?.fitScore);
      const bHasFit = Number.isFinite(b.item?.fitScore);
      if (aHasFit && bHasFit && b.item.fitScore !== a.item.fitScore) {
        return b.item.fitScore - a.item.fitScore;
      }
      if (aHasFit !== bHasFit) return aHasFit ? -1 : 1;
      return a.index - b.index;
    });
  } else if (sortBy === 'feasibility') {
    const tierRank = (tier) => (tier === 'fits' ? 2 : tier === 'workarounds' ? 1 : 0);
    indexed.sort((a, b) => {
      const aScore = a.feasibility?.numericScore;
      const bScore = b.feasibility?.numericScore;
      const aScored = aScore !== null && Number.isFinite(aScore);
      const bScored = bScore !== null && Number.isFinite(bScore);

      if (aScored && bScored) {
        const diff = bScore - aScore;
        if (Math.abs(diff) > 1e-9) return diff;
        const tierDiff = tierRank(b.feasibility.tier) - tierRank(a.feasibility.tier);
        if (tierDiff !== 0) return tierDiff;
        return a.index - b.index;
      }
      if (aScored !== bScored) return aScored ? -1 : 1;

      const aPhone = a.item?.resourceProfile?.requiresComputer === false ? 1 : 0;
      const bPhone = b.item?.resourceProfile?.requiresComputer === false ? 1 : 0;
      if (bPhone !== aPhone) return bPhone - aPhone;
      return a.index - b.index;
    });
  }

  const items = indexed.map((entry) => entry.item);

  return {
    items,
    totalCount: source.length,
    filteredCount: items.length,
    availableClusters,
  };
}

export function createDiscoveryCache() {
  let activeProfileSig = null;
  const byLimit = new Map();

  function clearIfProfileChanged(profileSig) {
    if (activeProfileSig !== null && activeProfileSig !== profileSig) {
      byLimit.clear();
      activeProfileSig = null;
    }
  }

  return {
    get(profileSig, maxDirections) {
      if (typeof profileSig !== 'string' || !profileSig) return null;
      const requestedLimit = Number(maxDirections);
      if (!Number.isInteger(requestedLimit) || requestedLimit <= 0) return null;

      clearIfProfileChanged(profileSig);
      if (activeProfileSig !== profileSig) return null;

      if (byLimit.has(requestedLimit)) {
        return cloneCachedResponse(byLimit.get(requestedLimit));
      }

      let bestLimit = Infinity;
      let bestEntry = null;
      for (const [cachedLimit, entry] of byLimit.entries()) {
        if (cachedLimit >= requestedLimit && cachedLimit < bestLimit) {
          bestLimit = cachedLimit;
          bestEntry = entry;
        }
      }

      if (!bestEntry) return null;

      const slicedDirections = bestEntry.directions.slice(0, requestedLimit);
      const slicedSummary = buildDiversitySummaryForSlice(
        slicedDirections,
        bestEntry.diversitySummary,
        bestEntry.directions.length
      );

      return {
        ...bestEntry,
        directions: slicedDirections,
        diversitySummary: slicedSummary,
      };
    },

    set(profileSig, maxDirections, normalized) {
      if (typeof profileSig !== 'string' || !profileSig) return;
      const limit = Number(maxDirections);
      if (!Number.isInteger(limit) || limit <= 0) return;
      if (!isPlainObject(normalized) || !Array.isArray(normalized.directions)) return;

      if (!isSupportedOnlineMode(normalized.mode)) {
        clearIfProfileChanged(profileSig);
        return;
      }

      clearIfProfileChanged(profileSig);
      activeProfileSig = profileSig;
      byLimit.set(limit, cloneCachedResponse(normalized));
    },

    invalidate() {
      activeProfileSig = null;
      byLimit.clear();
    },
  };
}

export function buildFallbackProfileInsights(
  draft,
  { equipmentOptions, budgetOptions } = {}
) {
  const answers = isPlainObject(draft?.answers) ? draft.answers : {};
  const explicitInterests = dedupeCaseInsensitive([
    ...cleanStringList(answers.interests),
    ...cleanStringList(draft?.customInterests),
  ]).slice(0, 30);

  const extractedThemes = explicitInterests.slice(0, 12).map((interest) => ({
    theme: interest,
    source: 'explicit_interest',
    matchedCues: [],
    note: 'Selected directly in your profile interests.',
  }));

  const activeConstraints = [];
  const hours = parseWeeklyHours(answers.weeklyHours);
  if (hours !== null) {
    if (hours <= 3) {
      activeConstraints.push({
        kind: 'weekly_hours',
        level: 'tight',
        label: `${hours} hr(s)/week available`,
        detail: 'Tight weekly schedule — keep starter exploration to short 20–30 minute steps.',
      });
    } else if (hours <= 7) {
      activeConstraints.push({
        kind: 'weekly_hours',
        level: 'adaptable',
        label: `${hours} hrs/week available`,
        detail: 'Moderate weekly schedule — aim for one focused milestone per week.',
      });
    }
  }

  const equipment = cleanString(answers.equipment).toLowerCase();
  const equipmentLabel = readOptionLabel(equipmentOptions, equipment);
  if (equipment === 'phone') {
    activeConstraints.push({
      kind: 'equipment',
      level: 'constrained',
      label: 'Phone-first access',
      detail: equipmentLabel
        ? `${equipmentLabel} — prioritize phone-friendly options while offline.`
        : 'Mainly using a phone — prioritize phone-friendly options while offline.',
    });
  } else if (equipment === 'none') {
    activeConstraints.push({
      kind: 'equipment',
      level: 'constrained',
      label: 'No reliable device access',
      detail: equipmentLabel
        ? `${equipmentLabel} — focus on offline reflection and library/school access first.`
        : 'No reliable device access right now — focus on offline reflection and library/school access first.',
    });
  } else if (equipment === 'limited') {
    activeConstraints.push({
      kind: 'equipment',
      level: 'adaptable',
      label: 'Unreliable internet',
      detail: equipmentLabel
        ? `${equipmentLabel} — offline-friendly drafts and saved guides work best.`
        : 'Unreliable internet — offline-friendly drafts and saved guides work best.',
    });
  }

  const budget = cleanString(answers.budget).toLowerCase();
  const budgetLabel = readOptionLabel(budgetOptions, budget);
  if (budget === 'tight') {
    activeConstraints.push({
      kind: 'budget',
      level: 'adaptable',
      label: 'Free-only budget',
      detail: budgetLabel
        ? `${budgetLabel} — prioritize zero-cost options and free tiers.`
        : 'Zero-cost exploration options and free tiers are prioritized.',
    });
  }

  const limitations = cleanString(answers.limitations);
  if (limitations) {
    const preview =
      limitations.length <= 120 ? limitations : `${limitations.slice(0, 117).trimEnd()}...`;
    activeConstraints.push({
      kind: 'personal_consideration',
      level: 'noted',
      label: 'Personal considerations noted',
      detail: `Factoring in your context: ${preview}`,
    });
  }

  const missingSignals = [];
  if (explicitInterests.length === 0) {
    missingSignals.push({
      field: 'interests',
      label: 'Interests not specified',
      detail:
        'Select interest chips in onboarding, or reconnect to the backend to analyze your written prompt.',
    });
  }

  const hasGoals =
    cleanStringList(answers.goalTypes).length > 0 ||
    Boolean(cleanString(answers.goalOther)) ||
    Boolean(cleanString(answers.shortTermGoals)) ||
    Boolean(cleanString(answers.longTermGoals));
  if (!hasGoals) {
    missingSignals.push({
      field: 'goals',
      label: 'Goals not specified',
      detail: 'Sharing short- or long-term goals helps distinguish career, project, and business directions.',
    });
  }

  const hasSkills =
    Boolean(cleanString(answers.technicalSkills)) ||
    Boolean(cleanString(answers.softSkills)) ||
    Boolean(cleanString(answers.projects)) ||
    Boolean(cleanString(answers.achievements));
  if (!hasSkills) {
    missingSignals.push({
      field: 'skills',
      label: 'Existing skills not listed',
      detail: 'Adding current technical or non-technical skills sharpens skill-gap estimates once connected.',
    });
  }

  if (hours === null) {
    missingSignals.push({
      field: 'weeklyHours',
      label: 'Weekly hours not set',
      detail: 'Adding realistic weekly hours unlocks time-feasibility pacing when connected to the backend.',
    });
  }

  if (!['full', 'limited', 'phone', 'none'].includes(equipment)) {
    missingSignals.push({
      field: 'equipment',
      label: 'Device access not set',
      detail: 'Sharing computer/phone access adapts experiments to your actual hardware when connected.',
    });
  }

  if (!['none', 'some', 'tight'].includes(budget)) {
    missingSignals.push({
      field: 'budget',
      label: 'Budget preference not set',
      detail: 'Indicating budget constraints highlights zero-cost entry options.',
    });
  }

  const hasWrittenPrompt = Boolean(cleanString(answers.discoveryPrompt));
  let summaryNote;
  if (hasWrittenPrompt) {
    summaryNote =
      'Offline local preview using only your confirmed profile selections. Natural-language theme, rejection, and conflict analysis for your written prompt requires the backend service.';
  } else if (explicitInterests.length > 0) {
    summaryNote =
      'Offline local preview grounded only in your confirmed profile selections. Natural-language theme and conflict analysis requires the backend service.';
  } else {
    summaryNote =
      'Offline local preview with no confirmed interests yet. Natural-language theme analysis requires the backend service, or you can select interests in onboarding.';
  }

  return {
    explicitInterests,
    inferredThemes: [],
    extractedThemes,
    rejectedThemes: [],
    conflicts: [],
    activeConstraints: activeConstraints.slice(0, 8),
    missingSignals: missingSignals.slice(0, 8),
    summaryNote,
  };
}

export function formatScoreDimensionLine(label, dim) {
  if (!dim || typeof dim !== 'object') return null;
  const hasNumericRatio =
    Number.isFinite(dim.score) && Number.isFinite(dim.max) && dim.max > 0;
  const ratio = hasNumericRatio ? `${dim.score}/${dim.max}` : 'not scored';
  const detail = typeof dim.detail === 'string' ? dim.detail.trim() : '';
  return detail ? `${label}: ${ratio} — ${detail}` : `${label}: ${ratio}`;
}

export function formatClusterLabel(cluster) {
  if (typeof cluster !== 'string' || !cluster.trim()) return '';
  const key = cluster.trim().toLowerCase();
  if (CLUSTER_LABELS.has(key)) return CLUSTER_LABELS.get(key);
  return key
    .split('-')
    .filter(Boolean)
    .map((word) => word[0].toUpperCase() + word.slice(1))
    .join(' ');
}

export function getOriginLabel(origin) {
  if (typeof origin === 'string' && ORIGIN_LABELS.has(origin)) {
    return ORIGIN_LABELS.get(origin);
  }
  return 'Baseline direction';
}

export function rankOpportunities(
  opportunities,
  profileInterests,
  profileGoals
) {
  const interestSet = new Set(
    (Array.isArray(profileInterests) ? profileInterests : [])
      .map((item) => String(item ?? '').trim().toLowerCase())
      .filter(Boolean)
  );

  const goalSet = new Set(
    (Array.isArray(profileGoals) ? profileGoals : [])
      .map((item) => String(item ?? '').trim().toLowerCase())
      .filter(Boolean)
  );

  const ranked = (Array.isArray(opportunities) ? opportunities : []).map((opportunity) => {
    const interestTags = Array.isArray(opportunity.interestTags) ? opportunity.interestTags : [];
    const goalTags = Array.isArray(opportunity.goalTags) ? opportunity.goalTags : [];

    // Find matching interests.
    const matchedInterests = interestTags.filter(
      (tag) => interestSet.has(String(tag).trim().toLowerCase())
    );

    // Find matching goals.
    const matchedGoals = goalTags.filter(
      (tag) => goalSet.has(String(tag).trim().toLowerCase())
    );

    // Count both types of matches.
    const interestMatchCount = matchedInterests.length;
    const goalMatchCount = matchedGoals.length;

    const totalMatchCount =
      interestMatchCount + goalMatchCount;

    return {
      ...opportunity,

      matchedInterests,
      matchedGoals,

      interestMatchCount,
      goalMatchCount,
      totalMatchCount,
    };
  });

  // Highest combined match count comes first (breaking ties by interest matches).
  ranked.sort(
    (a, b) =>
      b.totalMatchCount - a.totalMatchCount ||
      b.interestMatchCount - a.interestMatchCount
  );

  return ranked;
}

export function selectLocalFallbackDirections(
  catalog,
  profileInterests,
  profileGoals,
  { maxDirections = 6 } = {}
) {
  const rankedPool = rankOpportunities(catalog, profileInterests, profileGoals);
  const limit = Math.max(0, Math.min(maxDirections, rankedPool.length));

  if (limit === 0) {
    return {
      directions: [],
      diversitySummary: {
        totalCandidatesEvaluated: rankedPool.length,
        selectedCount: 0,
        distinctClustersRepresented: [],
        clusterCount: 0,
        note: 'No candidate directions were available.',
      },
    };
  }

  const selected = [];
  const selectedIds = new Set();
  const usedClusters = new Set();

  // Pass 1: select the strongest candidate per distinct domain cluster.
  for (const item of rankedPool) {
    if (selected.length >= limit) break;
    const cluster = String(item.domainCluster || item.id);
    if (usedClusters.has(cluster)) continue;
    selected.push({ ...item, origin: 'local_catalog_fallback' });
    selectedIds.add(item.id);
    usedClusters.add(cluster);
  }

  // Pass 2: fill any remaining slots with the next highest-ranked candidates.
  for (const item of rankedPool) {
    if (selected.length >= limit) break;
    if (selectedIds.has(item.id)) continue;
    selected.push({ ...item, origin: 'local_catalog_fallback' });
    selectedIds.add(item.id);
  }

  const distinctClustersRepresented = [];
  for (const item of selected) {
    const cluster = String(item.domainCluster || item.id);
    if (!distinctClustersRepresented.includes(cluster)) {
      distinctClustersRepresented.push(cluster);
    }
  }

  return {
    directions: selected,
    diversitySummary: {
      totalCandidatesEvaluated: rankedPool.length,
      selectedCount: selected.length,
      distinctClustersRepresented,
      clusterCount: distinctClustersRepresented.length,
      note:
        `Showing ${selected.length} of ${rankedPool.length} curated baseline directions ` +
        `across ${distinctClustersRepresented.length} domain cluster(s) ranked in your browser.`,
    },
  };
}
