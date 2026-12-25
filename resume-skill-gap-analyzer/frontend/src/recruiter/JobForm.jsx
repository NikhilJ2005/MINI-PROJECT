import { useState } from "react";
import { apiJson } from "../api";
import SkillEditor from "./SkillEditor";

/** Create a job, or edit one when `job` is given. Calls onSaved with the server's answer. */
function JobForm({ job, onSaved, onCancel }) {
  const [description, setDescription] = useState(job?.description || "");
  const [title, setTitle] = useState(job?.title || "");
  const [skills, setSkills] = useState(job?.skills || []);
  const [checking, setChecking] = useState(Boolean(job)); // the "check the skills" step
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");

  const run = async (label, action) => {
    setBusy(label);
    setError("");
    try {
      await action();
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy("");
    }
  };

  const findSkills = () => run("find", async () => {
    const found = await apiJson("/jobs/suggest-skills", { json: { description } });
    setSkills(found.skills);
    setTitle((t) => t || found.title);
    setChecking(true);
    if (!found.skills.length) setError("We found no skills in that text. Add them below.");
  });

  const save = (e) => {
    e.preventDefault();
    run("save", async () => {
      onSaved(await apiJson(job ? `/jobs/${job.id}` : "/jobs", {
        method: job ? "PUT" : "POST", json: { title, description, skills },
      }));
    });
  };

  return (
    <form className="panel job-form" onSubmit={save}>
      <h2>{job ? "Edit job" : "New job"}</h2>
      <label className="form-label" htmlFor="job-description">Job description</label>
      <textarea
        id="job-description" className="text-input" rows={checking ? 5 : 10} maxLength={20000}
        placeholder="Paste the job description here" value={description}
        onChange={(e) => setDescription(e.target.value)}
      />
      <div className="actions">
        <button
          type="button" className={checking ? "btn" : "btn btn-primary"}
          disabled={!description.trim() || Boolean(busy)} onClick={findSkills}
        >
          {busy === "find" ? "Reading..." : checking ? "Find skills again" : "Find skills"}
        </button>
        {!checking && (
          <button type="button" className="btn btn-link" onClick={() => setChecking(true)}>
            Type the skills myself
          </button>
        )}
      </div>

      {checking && (
        <>
          <label className="form-label" htmlFor="job-title">Job title</label>
          <input
            id="job-title" className="text-input" maxLength={120} required value={title}
            placeholder="e.g. Backend Developer" onChange={(e) => setTitle(e.target.value)}
          />
          <p className="form-label">Skills to look for</p>
          <p className="muted">Check this list. It decides who comes out on top.</p>
          <SkillEditor skills={skills} onChange={setSkills} />
        </>
      )}

      {error && <div className="error-message" role="alert">{error}</div>}
      <div className="actions">
        {checking && (
          <button
            type="submit" className="btn btn-primary"
            disabled={Boolean(busy) || !title.trim() || !skills.some((s) => s.must_have)}
          >
            {busy === "save" ? "Saving..." : job ? "Save and rank again" : "Create job"}
          </button>
        )}
        <button type="button" className="btn" onClick={onCancel}>Cancel</button>
      </div>
    </form>
  );
}

export default JobForm;
