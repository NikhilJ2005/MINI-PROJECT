// What this browser remembers: the recruiter's demo workspace, and a candidate's
// own checks. Nothing here is shared with other visitors.

const WORKSPACE_KEY = "workspaceToken";
const CHECKS_KEY = "myChecks";
export const SIGNED_OUT_EVENT = "workspace-ended";

function read(key, fallback) {
  try {
    return JSON.parse(localStorage.getItem(key)) ?? fallback;
  } catch {
    return fallback;
  }
}

export const getWorkspaceToken = () => localStorage.getItem(WORKSPACE_KEY) || "";
export const saveWorkspaceToken = (token) => localStorage.setItem(WORKSPACE_KEY, token);

/** Forget the workspace. `message` tells the visitor why, on the first screen. */
export function endWorkspace(message = "") {
  localStorage.removeItem(WORKSPACE_KEY);
  window.dispatchEvent(new CustomEvent(SIGNED_OUT_EVENT, { detail: message }));
}

const WEEK = 7 * 86400; // the server deletes them after this long

export const getMyChecks = () =>
  read(CHECKS_KEY, []).filter((c) => c.analyzed_at > Date.now() / 1000 - WEEK);

export function rememberCheck(report, filename) {
  const entry = {
    analysis_id: report.analysis_id,
    access_token: report.access_token,
    name: report.candidate_info?.name || filename,
    job: report.target_role,
    must_met: report.match.must_met,
    must_total: report.match.must_total,
    analyzed_at: Date.now() / 1000,
  };
  localStorage.setItem(CHECKS_KEY, JSON.stringify([entry, ...getMyChecks()].slice(0, 20)));
}

/** Remove one check from the list. Returns the ones that are left. */
export function forgetCheck(id) {
  const left = getMyChecks().filter((c) => c.analysis_id !== id);
  localStorage.setItem(CHECKS_KEY, JSON.stringify(left));
  return left;
}
