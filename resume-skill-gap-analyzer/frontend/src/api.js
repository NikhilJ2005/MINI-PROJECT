import { endWorkspace, getWorkspaceToken } from "./session";

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || "";

/**
 * Call the backend. Opens the visitor's demo workspace when there is one, and
 * throws an Error with a message that is safe to show when the request fails.
 */
export async function apiFetch(path, { headers, json, method, ...options } = {}) {
  const token = getWorkspaceToken();
  let res;
  try {
    res = await fetch(`${API_BASE_URL}${path}`, {
      ...options,
      method: method || (json ? "POST" : "GET"),
      headers: {
        ...(json ? { "Content-Type": "application/json" } : {}),
        ...(token ? { "X-Workspace-Token": token } : {}),
        ...headers,
      },
      ...(json ? { body: JSON.stringify(json) } : {}),
    });
  } catch {
    throw new Error("Could not reach the server. Check your connection and try again.");
  }
  if (res.ok) return res;

  // Proxies answer with HTML pages, so the body may not be JSON.
  const data = await res.json().catch(() => null);
  const message = typeof data?.detail === "string"
    ? data.detail
    : `The server had a problem (error ${res.status}). Please try again.`;
  if (res.status === 401 && token) endWorkspace(message);
  throw new Error(message);
}

export async function apiJson(path, options) {
  return (await apiFetch(path, options)).json();
}

/** Fetch a file and save it, using the name the server gave it. */
export async function downloadFile(path, fallbackName, headers) {
  const res = await apiFetch(path, { headers });
  const name = /filename="([^"]+)"/.exec(res.headers.get("Content-Disposition") || "")?.[1];
  const url = URL.createObjectURL(await res.blob());
  const link = document.createElement("a");
  link.href = url;
  link.download = name || fallbackName;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/** Lets a candidate reopen their own report without an account. */
export function analysisHeaders(token) {
  return token ? { "X-Analysis-Token": token } : {};
}
