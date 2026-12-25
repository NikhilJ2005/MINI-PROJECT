import { useState, useCallback, useEffect } from "react";
import { apiJson } from "./api";
import { CANDIDATE_TABS } from "./tabs";
import Header from "./Header";
import InputSection from "./InputSection";
import JDParser from "./JDParser";
import Results from "./Results";
import CodeChallenge from "./CodeChallenge";
import AnalysisHistory from "./AnalysisHistory";
import ErrorBoundary from "./ErrorBoundary";

function CandidateApp() {
  const [activeTab, setActiveTab] = useState(() => {
    const stored = localStorage.getItem("activeTab_candidate");
    return CANDIDATE_TABS.some((t) => t.id === stored) ? stored : "analyze";
  });
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [report, setReport] = useState(null);
  const [codeRunnerEnabled, setCodeRunnerEnabled] = useState(false);

  useEffect(() => {
    localStorage.setItem("activeTab_candidate", activeTab);
  }, [activeTab]);

  useEffect(() => {
    apiJson("/config")
      .then((config) => setCodeRunnerEnabled(config.code_runner_enabled))
      .catch(() => {}); // the challenge just stays hidden
  }, []);

  const startNew = useCallback(() => {
    setReport(null);
    setError("");
    setActiveTab("analyze");
  }, []);

  useEffect(() => {
    const handleKeyDown = (e) => {
      if (e.altKey && CANDIDATE_TABS[e.key - 1]) {
        e.preventDefault();
        setActiveTab(CANDIDATE_TABS[e.key - 1].id);
      } else if (e.altKey && e.key.toLowerCase() === "n") {
        e.preventDefault();
        startNew();
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [startNew]);

  return (
    <>
      <Header>
        <nav className="header-nav">
          <div className="header-nav-inner">
            <div className="navbar-links">
              {CANDIDATE_TABS.map((tab) => (
                <button
                  key={tab.id}
                  className={`navbar-link ${activeTab === tab.id ? "active" : ""}`}
                  aria-current={activeTab === tab.id ? "page" : undefined}
                  onClick={() => setActiveTab(tab.id)}
                >
                  <span className="navbar-link-icon">{tab.icon}</span>
                  {tab.label}
                </button>
              ))}
            </div>
          </div>
        </nav>
      </Header>

      <main className="container main-content">
        {activeTab === "analyze" && (
          <>
            <section className="input-section">
              <InputSection onError={setError} onAnalyze={setLoading} obtainedReport={setReport} />
            </section>
            {error && <div className="error-message" role="alert">{error}</div>}
            {loading && (
              <div className="loading-overlay">
                <div className="spinner-container">
                  <div className="spinner"></div>
                  <p className="loading-text">Checking your resume...</p>
                  <p className="loading-subtext">This can take up to a minute.</p>
                </div>
              </div>
            )}
            {report && <ErrorBoundary><Results report={report} /></ErrorBoundary>}
            {report && codeRunnerEnabled && <ErrorBoundary><CodeChallenge /></ErrorBoundary>}
          </>
        )}
        {activeTab === "jd-parser" && <JDParser />}
        {activeTab === "history" && (
          <AnalysisHistory
            activeAnalysisId={report?.analysis_id}
            onSelect={(loaded) => {
              setReport(loaded);
              setError("");
              setActiveTab("analyze");
            }}
            onNewAnalysis={startNew}
          />
        )}
      </main>

      <footer className="app-footer">
        <div className="container">
          <p>SkillSync demo. Uploads are deleted after 7 days.</p>
          <p className="shortcuts-hint">
            Shortcuts: Alt+1-{CANDIDATE_TABS.length} tabs | Alt+N new | Alt+D dark mode
          </p>
        </div>
      </footer>
    </>
  );
}

export default CandidateApp;
