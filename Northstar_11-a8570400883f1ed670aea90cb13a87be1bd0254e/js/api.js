const envBaseUrl =
  typeof import.meta !== 'undefined' && import.meta.env?.VITE_API_BASE_URL
    ? String(import.meta.env.VITE_API_BASE_URL)
    : '/api/v1';

const API_BASE_URL = envBaseUrl.replace(/\/$/, '');
const MAX_RETRY_AFTER_SECONDS = 86400;

export class ApiError extends Error {
  constructor(
    message,
    {
      status = null,
      code = null,
      detail = null,
      requestId = null,
      retryAfterSeconds = null,
      isRateLimit = false,
      isValidationError = false,
      isTimeout = false,
      isAbort = false,
    } = {}
  ) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.detail = detail;
    this.requestId = requestId;
    this.retryAfterSeconds = retryAfterSeconds;
    this.isRateLimit = Boolean(isRateLimit);
    this.isValidationError = Boolean(isValidationError);
    this.isTimeout = Boolean(isTimeout);
    this.isAbort = Boolean(isAbort);
  }
}

function readHeader(headers, name) {
  if (!headers) return null;
  if (typeof headers.get === 'function') {
    const value = headers.get(name);
    return typeof value === 'string' && value.trim() ? value.trim() : null;
  }
  return null;
}

function parseRetryAfter(headerValue) {
  if (typeof headerValue !== 'string') return null;
  const trimmed = headerValue.trim();
  if (!trimmed) return null;

  if (/^\d+(?:\.\d+)?$/.test(trimmed)) {
    const seconds = Math.ceil(Number(trimmed));
    if (Number.isFinite(seconds) && seconds > 0) {
      return Math.min(seconds, MAX_RETRY_AFTER_SECONDS);
    }
    return null;
  }

  const parsedMs = Date.parse(trimmed);
  if (Number.isFinite(parsedMs)) {
    const deltaSeconds = Math.ceil((parsedMs - Date.now()) / 1000);
    if (Number.isFinite(deltaSeconds) && deltaSeconds > 0) {
      return Math.min(deltaSeconds, MAX_RETRY_AFTER_SECONDS);
    }
  }

  return null;
}

function formatErrorDetail(rawDetail) {
  if (typeof rawDetail === 'string') {
    const trimmed = rawDetail.trim();
    return trimmed || null;
  }

  if (Array.isArray(rawDetail)) {
    const messages = [];
    const seen = new Set();

    for (const item of rawDetail) {
      let text = '';
      if (typeof item === 'string') {
        text = item.trim();
      } else if (item && typeof item === 'object' && typeof item.msg === 'string') {
        text = item.msg.trim();
      }
      if (!text || seen.has(text)) continue;
      seen.add(text);
      messages.push(text);
    }

    return messages.length > 0 ? messages.join('; ') : null;
  }

  return null;
}

function buildHttpApiError(response, body) {
  const status = typeof response?.status === 'number' ? response.status : null;
  const envelope = body && typeof body === 'object' && !Array.isArray(body) ? body : {};
  const errorBlock =
    envelope.error && typeof envelope.error === 'object' && !Array.isArray(envelope.error)
      ? envelope.error
      : null;

  const code =
    typeof errorBlock?.code === 'string' && errorBlock.code.trim()
      ? errorBlock.code.trim()
      : null;

  const envelopeMessage =
    typeof errorBlock?.message === 'string' && errorBlock.message.trim()
      ? errorBlock.message.trim()
      : null;

  const detail = formatErrorDetail(envelope.detail);
  const requestId =
    (typeof errorBlock?.requestId === 'string' && errorBlock.requestId.trim()
      ? errorBlock.requestId.trim()
      : null) || readHeader(response?.headers, 'X-Request-ID');

  const retryAfterSeconds = parseRetryAfter(readHeader(response?.headers, 'Retry-After'));
  const isRateLimit = status === 429 || code === 'rate_limit_exceeded';
  const isValidationError =
    status === 400 ||
    status === 413 ||
    status === 422 ||
    code === 'validation_error' ||
    code === 'payload_too_large';

  const message =
    detail ||
    envelopeMessage ||
    (status !== null ? `API request failed: ${status}` : 'API request failed.');

  return new ApiError(message, {
    status,
    code,
    detail: detail ?? envelopeMessage,
    requestId,
    retryAfterSeconds,
    isRateLimit,
    isValidationError,
    isTimeout: false,
    isAbort: false,
  });
}

async function requestJson(path, options = {}) {
  const { signal, timeoutMs, headers, ...fetchOptions } = options;

  if (signal?.aborted) {
    throw new ApiError('Request was cancelled.', {
      status: null,
      code: 'aborted',
      detail: 'Request was cancelled.',
      isAbort: true,
      isTimeout: false,
    });
  }

  const hasTimeout =
    typeof timeoutMs === 'number' && Number.isFinite(timeoutMs) && timeoutMs > 0;
  const controller = signal || hasTimeout ? new AbortController() : null;
  let didTimeout = false;
  let callerAborted = false;
  let timeoutId = null;

  const onCallerAbort = () => {
    callerAborted = true;
    controller?.abort();
  };

  if (signal && controller) {
    signal.addEventListener('abort', onCallerAbort, { once: true });
  }

  if (hasTimeout && controller) {
    timeoutId = setTimeout(() => {
      didTimeout = true;
      controller.abort();
    }, timeoutMs);
  }

  try {
    const response = await fetch(`${API_BASE_URL}${path}`, {
      ...fetchOptions,
      ...(controller ? { signal: controller.signal } : {}),
      headers: {
        'Content-Type': 'application/json',
        ...(headers ?? {}),
      },
    });

    if (!response.ok) {
      const errorBody = await response.json().catch(() => ({}));
      throw buildHttpApiError(response, errorBody);
    }

    return await response.json();
  } catch (error) {
    if (error instanceof ApiError) {
      throw error;
    }

    if (didTimeout) {
      throw new ApiError('Request timed out.', {
        status: null,
        code: 'timeout',
        detail: 'Request timed out.',
        isTimeout: true,
        isAbort: false,
      });
    }

    if (callerAborted || signal?.aborted || error?.name === 'AbortError') {
      throw new ApiError('Request was cancelled.', {
        status: null,
        code: 'aborted',
        detail: 'Request was cancelled.',
        isAbort: true,
        isTimeout: false,
      });
    }

    const message =
      error instanceof Error && error.message ? error.message : 'Network request failed.';
    throw new ApiError(message, {
      status: null,
      code: 'network_error',
      detail: message,
      isTimeout: false,
      isAbort: false,
    });
  } finally {
    if (timeoutId !== null) {
      clearTimeout(timeoutId);
    }
    if (signal) {
      signal.removeEventListener('abort', onCallerAbort);
    }
  }
}

export function getHealth({ signal, timeoutMs = 4000 } = {}) {
  return requestJson('/health', { method: 'GET', signal, timeoutMs });
}

export function getRecommendations(profile, opportunities) {
  return requestJson('/recommendations', {
    method: 'POST',
    body: JSON.stringify({ profile, opportunities }),
  });
}

export function discoverDirections(
  profile,
  { maxDirections = 6, signal, timeoutMs = 8000 } = {}
) {
  return requestJson('/discovery/directions', {
    method: 'POST',
    body: JSON.stringify({ profile, maxDirections }),
    signal,
    timeoutMs,
  });
}

export function searchResearch({
  query,
  maxResults = 5,
  topic = 'general',
  timeRange = null,
}) {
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
