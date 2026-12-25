import { useState } from "react";
import "./cssFile/JDParser.css";

import { apiJson } from "./api";
import { saveMyRole } from "./session";
import { useUserRole } from "./UserRoleContext";

function JDParser() {
  const { userRole } = useUserRole();
  const [description, setDescription] = useState("");
  const [roleName, setRoleName] = useState("");
  const [result, setResult] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!description.trim()) { setError("Paste a job description."); return; }

    setLoading(true);
    setError("");
    setResult(null);

    try {
      const parsed = await apiJson("/parse-job-description", {
        json: { description, role_name: roleName },
      });
      const savedHere = userRole === "candidate" && parsed.required_skills.length > 0;
      if (savedHere) {
        saveMyRole(parsed.role_name, {
          required_skills: parsed.required_skills,
          nice_to_have: parsed.nice_to_have,
        });
      }
      setResult({ ...parsed, saved_here: savedHere });
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="jd-parser">
      <h2>Job Description Parser</h2>
      <p className="jd-desc">Paste a job description to auto-extract skills and create a custom role.</p>

      <form onSubmit={handleSubmit} className="jd-form">
        <div className="form-group">
          <label className="form-label">Role Name (optional)</label>
          <input
            type="text"
            className="text-input"
            placeholder="e.g. Senior ML Engineer"
            value={roleName}
            onChange={(e) => setRoleName(e.target.value)}
          />
        </div>

        <div className="form-group">
          <label className="form-label">Job Description</label>
          <textarea
            className="jd-textarea"
            rows={12}
            placeholder="Paste the full job description here..."
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            maxLength={50000}
          />
        </div>

        <button type="submit" className="submit-btn" disabled={loading}>
          {loading ? "Parsing..." : "Parse Job Description"}
        </button>
      </form>

      {error && <div className="error-msg">{error}</div>}

      {result && (
        <div className="jd-results">
          <h3>{result.role_name}</h3>
          <p className="skills-found">{result.total_skills_found} skills extracted</p>
          {(result.added_to_roles || result.saved_here) && (
            <p className="added-notice">{result.saved_here
              ? "Saved in this browser. Pick it as your target role on the Analyze tab."
              : "This role has been added and is now available for analysis!"}</p>
          )}

          <div className="skills-columns">
            <div className="skills-col">
              <h4>Required Skills ({result.required_skills.length})</h4>
              <div className="skill-tags">
                {result.required_skills.map((s, i) => (
                  <span className="skill-tag required" key={i}>{s}</span>
                ))}
              </div>
            </div>
            <div className="skills-col">
              <h4>Nice to Have ({result.nice_to_have.length})</h4>
              <div className="skill-tags">
                {result.nice_to_have.map((s, i) => (
                  <span className="skill-tag nice" key={i}>{s}</span>
                ))}
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

export default JDParser;
