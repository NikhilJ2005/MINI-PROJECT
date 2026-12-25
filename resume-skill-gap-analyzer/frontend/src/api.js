import { getRecruiterToken, signOutRecruiter } from "./session";

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || "";

/**
 * Call the backend. Signs the request when a recruiter is signed in, and throws
 * an Error with a message that is safe to show when the request fails.
 */
export async function apiFetch(path, { headers, json, ...options } = {}) {
  const token = getRecruiterToken();
  let res;
  try {
    res = await fetch(`${API_BASE_URL}${path}`, {
      ...options,
      headers: {
        ...(json ? { "Content-Type": "application/json" } : {}),
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
        ...headers,
      },
      ...(json ? { method: "POST", body: JSON.stringify(json) } : {}),
    });
  } catch {
    throw new Error("Could not reach the server. Check your connection and try again.");
  }
  if (res.ok) return res;

  // Proxies answer with HTML pages, so the body may not be JSON.
  const data = await res.json().catch(() => null);
  if (res.status === 401 && token) signOutRecruiter();
  throw new Error(
    typeof data?.detail === "string"
      ? data.detail
      : `The server had a problem (error ${res.status}). Please try again.`
  );
}

export async function apiJson(path, options) {
  return (await apiFetch(path, options)).json();
}

/** Lets a candidate reopen their own report without an account. */
export function analysisHeaders(token) {
  return token ? { "X-Analysis-Token": token } : {};
}
