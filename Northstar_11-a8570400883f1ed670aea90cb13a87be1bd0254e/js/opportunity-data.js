import directionsCatalog from '../shared/directions-catalog.json' with { type: 'json' };

// Single source of truth shared with the backend discovery catalog (backend/app/catalog.py).
export const DIRECTIONS_CATALOG = directionsCatalog;

// Backwards-compatible alias preserved for existing callers.
export const SAMPLE_OPPORTUNITIES = DIRECTIONS_CATALOG;
