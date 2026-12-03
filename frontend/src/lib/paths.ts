// The app's own addresses. Ids and hosts come from the API or the location bar, so each is
// encoded as one path segment.

export function reportPath(id: string): string {
  return `/reports/${encodeURIComponent(id)}`;
}

export function historyPath(host: string): string {
  return `/sites/${encodeURIComponent(host)}`;
}

/**
 * The `[host]` route segment as a host name. A host name never contains "%", so one that
 * does arrived percent-encoded and is decoded; if it can't be, it is kept as it is and the
 * API will report it as not found.
 */
export function hostFromParam(segment: string): string {
  if (!segment.includes("%")) return segment;
  try {
    return decodeURIComponent(segment);
  } catch {
    return segment;
  }
}
