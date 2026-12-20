const envBaseUrl =
  typeof import.meta !== 'undefined' && import.meta.env?.VITE_API_BASE_URL
    ? String(import.meta.env.VITE_API_BASE_URL)
    : '/api/v1';

const API_BASE_URL = envBaseUrl.replace(/\/$/, '');

async function requestJson(path, options = {}) {
  const response = await fetch(`${API_BASE_URL}${path}`, {
    headers: {
      'Content-Type': 'application/json',
      ...(options.headers ?? {}),
    },
    ...options,
  });

  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    const detail = Array.isArray(error.detail)
      ? error.detail.map((item) => item?.msg || String(item)).join('; ')
      : error.detail;
    throw new Error(detail || `API request failed: ${response.status}`);
  }

  return response.json();
}

export function getHealth() {
  return requestJson('/health', { method: 'GET' });
}

export function getRecommendations(profile, opportunities) {
  return requestJson('/recommendations', {
    method: 'POST',
    body: JSON.stringify({ profile, opportunities }),
  });
}

export function discoverDirections(profile, { maxDirections = 6 } = {}) {
  return requestJson('/discovery/directions', {
    method: 'POST',
    body: JSON.stringify({ profile, maxDirections }),
  });
}

export function searchResearch({ query, maxResults = 5, topic = 'general', timeRange = null }) {
  return requestJson('/research/search', {
    method: 'POST',
    body: JSON.stringify({
      query,
      max_results: maxResults,
      topic,
      time_range: timeRange,
    }),
  });
}

export function evaluateEvidence(query, sources) {
  return requestJson('/research/evaluate', {
    method: 'POST',
    body: JSON.stringify({ query, sources }),
  });
}
