import { useEffect, useRef, useState } from "react";
import { apiJson } from "../api";
import { rememberCheck } from "../session";
import { SAMPLE_JOB, SAMPLE_RESUME } from "./sample";

function CheckForm({ onResult }) {
  const input = useRef(null);
  const [file, setFile] = useState(null);
  const [description, setDescription] = useState("");
  const [role, setRole] = useState("");
  const [roles, setRoles] = useState([]);
  const [github, setGithub] = useState("");
  const [dragging, setDragging] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    apiJson("/job-roles").then((r) => setRoles(r.job_roles)).catch(() => {});
  }, []);

  const pick = (picked) => {
    if (!picked) return;
    const ok = /\.(pdf|docx|txt|png|jpe?g)$/i.test(picked.name);
    setError(ok ? "" : "Use a PDF, Word (.docx), text or image file.");
    if (ok) setFile(picked);
  };

  const check = async (resume, jobText, roleName) => {
    setBusy(true);
    setError("");
    const body = new FormData();
    body.append("resume_file", resume);
    body.append("github_username", github);
    body.append(jobText.trim() ? "description" : "target_role", jobText.trim() ? jobText : roleName);
    try {
      const report = await apiJson("/analyze", { method: "POST", body });
      rememberCheck(report, resume.name);
      onResult(report);
    } catch (err) {
      setError(err.message);
      setBusy(false);
    }
  };

  const trySample = () => {
    const resume = new File([SAMPLE_RESUME], "sample-resume.txt", { type: "text/plain" });
    setFile(resume);
    setDescription(SAMPLE_JOB);
    check(resume, SAMPLE_JOB, "");
  };

  if (busy) {
    return (
      <section className="panel checking" role="status">
        <div className="spinner"></div>
        <p><strong>Checking your resume...</strong></p>
        <p className="muted">This usually takes about 10 seconds, because the AI tips are written for you.</p>
      </section>
    );
  }

  return (
    <form
      className="panel"
      onSubmit={(e) => { e.preventDefault(); check(file, description, role); }}
    >
      <h1>Check your resume before you apply</h1>
      <p className="muted">See what the job wants that your resume doesn&rsquo;t show yet.</p>

      <p className="form-label">1. Your resume</p>
      <div
        className={`drop-zone ${dragging ? "dragging" : ""}`}
        onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => { e.preventDefault(); setDragging(false); pick(e.dataTransfer.files[0]); }}
      >
        <p>{file ? <strong>{file.name}</strong> : "Drop your resume here (PDF, Word, text or a clear photo)"}</p>
        <button type="button" className="btn" onClick={() => input.current.click()}>
          {file ? "Choose another file" : "Choose file"}
        </button>
        <input
          ref={input} type="file" hidden accept=".pdf,.docx,.txt,.png,.jpg,.jpeg" aria-label="Resume file"
          onChange={(e) => { pick(e.target.files[0]); e.target.value = ""; }}
        />
      </div>

      <label className="form-label" htmlFor="description">2. The job</label>
      <textarea
        id="description" className="text-input" rows={7} maxLength={20000} value={description}
        placeholder="Paste the job description here" onChange={(e) => setDescription(e.target.value)}
      />
      {!description.trim() && (
        <p className="or-role">
          <label htmlFor="role">No job description? Pick a common role:</label>{" "}
          <select id="role" className="text-input" value={role} onChange={(e) => setRole(e.target.value)}>
            <option value="">Choose a role</option>
            {roles.map((name) => <option key={name}>{name}</option>)}
          </select>
        </p>
      )}

      <details>
        <summary>Add your GitHub (optional)</summary>
        <label className="form-label" htmlFor="github">GitHub username</label>
        <input
          id="github" className="text-input" value={github} maxLength={39} autoComplete="off"
          onChange={(e) => setGithub(e.target.value.replace(/[^a-zA-Z0-9-]/g, ""))}
        />
        <p className="muted">It can mark skills as verified. It never lowers your result.</p>
      </details>

      {error && <div className="error-message" role="alert">{error}</div>}
      <div className="actions">
        <button type="submit" className="btn btn-primary" disabled={!file || !(description.trim() || role)}>
          Check my resume
        </button>
        <button type="button" className="btn" onClick={trySample}>Try it with a sample</button>
      </div>
    </form>
  );
}

export default CheckForm;
