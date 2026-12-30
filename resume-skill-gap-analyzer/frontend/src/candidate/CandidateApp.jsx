import { useState } from "react";
import { analysisHeaders, apiJson } from "../api";
import { forgetCheck, getMyChecks } from "../session";
import { showToast } from "../Toast";
import CheckForm from "./CheckForm";
import CheckResult from "./CheckResult";

function CandidateApp() {
  const [report, setReport] = useState(null);
  const [checks, setChecks] = useState(getMyChecks);

  const open = async ({ analysis_id: id, access_token: token }) => {
    try {
      const saved = await apiJson(`/analysis/${id}`, { headers: analysisHeaders(token) });
      setReport({ ...saved, analysis_id: id, access_token: token });
    } catch (err) {
      showToast(err.message, "error");
    }
  };

  const remove = async (check) => {
    if (!window.confirm(`Delete this check and the resume you uploaded for it?`)) return;
    try {
      await apiJson(`/analysis/${check.analysis_id}`, {
        method: "DELETE", headers: analysisHeaders(check.access_token),
      });
      setChecks(forgetCheck(check.analysis_id));
      showToast("Deleted");
    } catch (err) {
      showToast(err.message, "error");
    }
  };

  if (report) return <CheckResult report={report} onBack={() => setReport(null)} />;

  return (
    <>
      <CheckForm onResult={(result) => { setReport(result); setChecks(getMyChecks()); window.scrollTo(0, 0); }} />
      {checks.length > 0 && (
        <section className="panel">
          <h2>Your earlier checks</h2>
          <ul className="earlier">
            {checks.map((check) => (
              <li key={check.analysis_id}>
                <button className="btn-link" onClick={() => open(check)}>{check.job}</button>{" "}
                <span className="muted">
                  {check.name} · {check.must_met} of {check.must_total} must-haves ·{" "}
                  {new Date(check.analyzed_at * 1000).toLocaleDateString([], { day: "numeric", month: "short" })}
                </span>{" "}
                <button className="btn-link danger" onClick={() => remove(check)}>Delete</button>
              </li>
            ))}
          </ul>
          <p className="muted">Only this browser can open these. They are deleted after 7 days.</p>
        </section>
      )}
    </>
  );
}

export default CandidateApp;
