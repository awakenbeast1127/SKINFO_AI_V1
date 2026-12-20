

/**
 * Skinfo AI Local Recommendation & Offline Fallback Engine
 *
 * Ranks catalog directions using:
 * 1. Interest alignment
 * 2. Goal alignment
 * 3. Cluster-diverse selection when operating in offline browser fallback mode
 */

const CLUSTER_LABELS = {
  'ai-workflows': 'AI & Workflows',
  'creator-media': 'Creator Media',
  entrepreneurship: 'Entrepreneurship',
  'design-ux': 'Design & UX',
  'finance-analytics': 'Finance & Analytics',
  'science-research': 'Science & Research',
  'psychology-people': 'Behaviour & Research',
  'writing-comms': 'Writing & Comms',
  'software-building': 'Software Building',
  'community-media': 'Community & Media',
  'operations-impact': 'Operations & Impact',
  'service-business': 'Service Business',
};

const ORIGIN_LABELS = {
  curated_baseline: 'Curated baseline',
  local_catalog_fallback: 'Local baseline',
};

const REQUIRED_TEXT_FIELDS = ['id', 'title', 'description', 'whyExplore', 'experiment'];
const REQUIRED_LIST_FIELDS = ['skills', 'paths', 'interestTags'];

function cleanStringList(value) {
  if (!Array.isArray(value)) return [];
  return value.filter((item) => typeof item === 'string' && item.trim() !== '');
}

export function isValidDirection(item) {
  if (!item || typeof item !== 'object' || Array.isArray(item)) return false;
  return (
    REQUIRED_TEXT_FIELDS.every(
      (field) => typeof item[field] === 'string' && item[field].trim() !== ''
    ) &&
    REQUIRED_LIST_FIELDS.every((field) => Array.isArray(item[field]))
  );
}

export function sanitizeDirectionForDisplay(item) {
  const sanitized = {
    ...item,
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

  if (item.analysis && typeof item.analysis === 'object' && !Array.isArray(item.analysis)) {
    sanitized.analysis = {
      summary: typeof item.analysis.summary === 'string' ? item.analysis.summary.trim() : '',
      strengths: cleanStringList(item.analysis.strengths),
      nextSteps: cleanStringList(item.analysis.nextSteps),
      caveat: typeof item.analysis.caveat === 'string' ? item.analysis.caveat.trim() : '',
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

  if (result.directions.length === 0) {
    return {
      mode: result.mode,
      disclaimer: result.disclaimer,
      diversitySummary: result.diversitySummary ?? null,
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
    directions: validDirections,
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
  if (CLUSTER_LABELS[key]) return CLUSTER_LABELS[key];
  return key
    .split('-')
    .filter(Boolean)
    .map((word) => word[0].toUpperCase() + word.slice(1))
    .join(' ');
}

export function getOriginLabel(origin) {
  if (typeof origin === 'string' && ORIGIN_LABELS[origin]) {
    return ORIGIN_LABELS[origin];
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
