/**
 * Converts API error payloads into readable text without relying on implicit
 * JavaScript object-to-string coercion ("[object Object]").
 */
export function formatApiErrorPayload(payload: unknown): string | null {
  const seen = new WeakSet<object>();

  const visit = (value: unknown, depth: number): string | null => {
    if (depth > 8 || value == null) return null;

    if (typeof value === "string") {
      const text = value.trim();
      return text || null;
    }

    if (typeof value === "number" || typeof value === "boolean") {
      return String(value);
    }

    if (Array.isArray(value)) {
      const parts = value
        .map(item => visit(item, depth + 1))
        .filter((item): item is string => Boolean(item));
      return parts.length ? [...new Set(parts)].join("; ") : null;
    }

    if (typeof value === "object") {
      if (seen.has(value)) return null;
      seen.add(value);

      const record = value as Record<string, unknown>;
      const preferredKeys = ["detail", "message", "error", "errors", "reasons", "title"];
      const preferred = preferredKeys
        .map(key => visit(record[key], depth + 1))
        .filter((item): item is string => Boolean(item));

      const metadata = Object.entries(record)
        .filter(([key]) => !preferredKeys.includes(key))
        .map(([key, nested]) => {
          const formatted = visit(nested, depth + 1);
          return formatted ? `${key}: ${formatted}` : null;
        })
        .filter((item): item is string => Boolean(item));

      const combined = [...preferred, ...metadata];
      if (combined.length) return [...new Set(combined)].join("; ");

      try {
        const serialized = JSON.stringify(value);
        return serialized && serialized !== "{}" ? serialized : null;
      } catch {
        return null;
      }
    }

    return null;
  };

  return visit(payload, 0);
}

export function getApiErrorMessage(payload: unknown, fallback: string): string {
  return formatApiErrorPayload(payload) ?? fallback;
}
