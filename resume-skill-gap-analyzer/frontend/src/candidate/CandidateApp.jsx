import { lazy, Suspense, useEffect, useState } from "react";
import { analysisHeaders, apiJson } from "../api";
import { getMyChecks } from "../session";
import { showToast } from "../Toast";
import CheckForm from "./CheckForm";
import CheckResult from "./CheckResult";

const CodeChallenge = lazy(() => import("../CodeChallenge"));

function CandidateApp() {
  const [report, setReport] = useState(null);
  const [codeRunnerEnabled, setCodeRunnerEnabled] = useState(false);

  useEffect(() => {
    apiJson("/config")
      .then((config) => setCodeRunnerEnabled(config.code_runner_enabled))
      .catch(() => {}); // the challenge just stays hidden
  }, []);

  const open = async ({ analysis_id: id, access_token: token }) => {
    try {
      const saved = await apiJson(`/analysis/${id}`, { headers: analysisHeaders(token) });
      setReport({ ...saved, analysis_id: id, access_token: token });
    } catch (err) {
      showToast(err.message, "error");
    }
  };

  if (report) {
    return (
      <>
        <CheckResult report={report} onBack={() => setReport(null)} />
        {codeRunnerEnabled && <Suspense fallback={null}><CodeChallenge /></Suspense>}
      </>
    );
  }

  const checks = getMyChecks();
  return (
    <>
      <CheckForm onResult={(result) => { setReport(result); window.scrollTo(0, 0); }} />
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
                </span>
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
