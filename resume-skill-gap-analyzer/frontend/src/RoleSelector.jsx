import { useState } from "react";
import { apiJson } from "./api";
import { getWorkspaceToken, saveWorkspaceToken } from "./session";
import { useUserRole } from "./UserRoleContext";
import "./cssFile/RoleSelector.css";

function RoleSelector() {
  const { setUserRole, notice } = useUserRole();
  const [starting, setStarting] = useState(false);
  const [error, setError] = useState("");

  const startRecruiter = async () => {
    if (getWorkspaceToken()) return setUserRole("recruiter");
    setStarting(true);
    setError("");
    try {
      saveWorkspaceToken((await apiJson("/demo/recruiter", { method: "POST" })).token);
      setUserRole("recruiter");
    } catch (err) {
      setError(err.message);
      setStarting(false);
    }
  };

  return (
    <div className="role-selector-page">
      <div className="role-selector-overlay"></div>
      <main className="role-selector-content">
        <div className="role-selector-brand">
          <span className="role-brand-icon">{"\u25C6"}</span>
          <span className="role-brand-name">SkillSync</span>
        </div>
        <h1 className="role-selector-title">See who fits the job, and why</h1>
        <p className="role-selector-subtitle">
          Try it with one click. No email or password needed.
        </p>
        {(error || notice) && <div className="error-message" role="alert">{error || notice}</div>}

        <div className="role-cards">
          <button className="role-card role-card-recruiter" onClick={startRecruiter} disabled={starting}>
            <h2 className="role-card-title">I'm hiring</h2>
            <p className="role-card-desc">
              Got 50 resumes for one job? Find out who to interview first.
            </p>
            <ul className="role-card-features">
              <li>Paste a job description and add resumes</li>
              <li>See the resume line behind every skill</li>
              <li>Compare people and get interview questions</li>
            </ul>
            <span className="role-card-cta">
              {starting ? "Opening..." : "Continue as Demo Recruiter"}
            </span>
          </button>

          <button className="role-card role-card-candidate" onClick={() => setUserRole("candidate")}>
            <h2 className="role-card-title">I'm applying</h2>
            <p className="role-card-desc">
              Check your resume against the job before you send it.
            </p>
            <ul className="role-card-features">
              <li>See which skills are missing</li>
              <li>Get tips to improve your resume</li>
              <li>Practise likely interview questions</li>
            </ul>
            <span className="role-card-cta">Continue as Demo Candidate</span>
          </button>
        </div>

        <p className="role-selector-privacy">
          This is a demo. What you upload is visible only in this browser and is deleted after 7 days.
          Only upload resumes you have permission to use.
        </p>
      </main>
    </div>
  );
}

export default RoleSelector;
