// What this browser remembers: the recruiter's demo workspace, and a candidate's
// own analyses and custom roles. Nothing here is shared with other visitors.

const WORKSPACE_KEY = "workspaceToken";
const ANALYSES_KEY = "myAnalyses";
const ROLES_KEY = "myRoles";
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

export const getMyAnalyses = () => read(ANALYSES_KEY, []);

export function rememberAnalysis(report, filename) {
  const entry = {
    analysis_id: report.analysis_id,
    access_token: report.access_token,
    candidate_name: report.candidate_info?.name || "",
    resume_filename: filename,
    target_role: report.target_role,
    match_score: report.executive_summary?.match_score,
    analyzed_at: Date.now() / 1000,
  };
  localStorage.setItem(ANALYSES_KEY, JSON.stringify([entry, ...getMyAnalyses()].slice(0, 50)));
}

export const getMyRoles = () => read(ROLES_KEY, {});

export function saveMyRole(name, role) {
  localStorage.setItem(ROLES_KEY, JSON.stringify({ ...getMyRoles(), [name]: role }));
}
