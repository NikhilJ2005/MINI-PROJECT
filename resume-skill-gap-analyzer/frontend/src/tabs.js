const ALL_TABS = [
  { id: "analyze", label: "Analyze", icon: "\uD83D\uDD0D", roles: ["candidate", "recruiter"] },
  { id: "batch", label: "Batch", icon: "\uD83D\uDCC2", roles: ["recruiter"] },
  { id: "candidates", label: "Candidates", icon: "\uD83D\uDC65", roles: ["recruiter"] },
  { id: "rankings", label: "Rankings", icon: "\uD83C\uDFC6", roles: ["recruiter"] },
  { id: "compare", label: "Compare", icon: "\u2696\uFE0F", roles: ["recruiter"] },
  { id: "jd-parser", label: "JD Parser", icon: "\uD83D\uDCCB", roles: ["candidate", "recruiter"] },
  { id: "dashboard", label: "Dashboard", icon: "\uD83D\uDCCA", roles: ["recruiter"] },
  { id: "history", label: "History", icon: "\uD83D\uDD52", roles: ["candidate", "recruiter"] },
];

export function getVisibleTabs(role) {
  return ALL_TABS.filter((tab) => tab.roles.includes(role));
}
