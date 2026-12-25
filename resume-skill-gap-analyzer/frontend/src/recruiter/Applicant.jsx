import { useState } from "react";
import { apiJson } from "../api";
import { showToast } from "../Toast";

const DECISIONS = [["shortlist", "Shortlist"], ["maybe", "Maybe"], ["reject", "Reject"]];

function SkillProof({ title, skills }) {
  if (!skills.length) return null;
  return (
    <div>
      <h4>{title}</h4>
      <ul className="proof">
        {skills.map((s) => {
          const kind = !s.found ? "missing" : s.from_work ? "used" : "listed";
          const label = { missing: "Not found", used: "Used in a job or project", listed: "Only mentioned" }[kind];
          return (
            <li key={s.skill} className={`proof-${kind}`}>
              <p>
                <span className="proof-icon" aria-hidden="true">{{ missing: "✕", used: "✓", listed: "○" }[kind]}</span>
                <strong>{s.skill}</strong> <span className="muted">{label}{s.via && ` (through ${s.via})`}</span>
              </p>
              {s.found && <blockquote>{s.line}</blockquote>}
            </li>
          );
        })}
      </ul>
    </div>
  );
}

/** One person: rank, must-haves met, the decision, and the proof when opened. */
function Applicant({ jobId, person, onChange, onRemove }) {
  const [open, setOpen] = useState(false);
  const [notes, setNotes] = useState(person.notes);
  const [resume, setResume] = useState("");
  const { match } = person;
  const url = `/jobs/${jobId}/applicants/${person.id}`;

  const save = async (changes) => {
    onChange(person.id, changes); // show it at once, put it back if saving fails
    try {
      await apiJson(url, { method: "PATCH", json: changes });
      return true;
    } catch (err) {
      onChange(person.id, { status: person.status, notes: person.notes });
      showToast(err.message, "error");
      return false;
    }
  };

  const saveNotes = async () => {
    if (notes !== person.notes && await save({ notes })) showToast("Notes saved");
  };

  const toggleResume = async () => {
    if (resume) return setResume("");
    try {
      setResume((await apiJson(`${url}/resume`)).text);
    } catch (err) {
      showToast(err.message, "error");
    }
  };

  const remove = async () => {
    if (!window.confirm(`Remove ${person.name} and their resume from this job?`)) return;
    try {
      await apiJson(url, { method: "DELETE" });
      onRemove(person.id);
    } catch (err) {
      showToast(err.message, "error");
    }
  };

  return (
    <li className={`applicant is-${person.status}`}>
      <div className="applicant-row">
        <span className="rank" title="Rank">{person.rank}</span>
        <button className="applicant-main" aria-expanded={open} onClick={() => setOpen(!open)}>
          <span className="applicant-name">{person.name}</span>
          <span className="must-met">
            <strong>{match.must_met} of {match.must_total}</strong> must-haves
            <span className="dots" aria-hidden="true">
              {match.must_have.map((s) => (
                <i key={s.skill} className={!s.found ? "" : s.from_work ? "used" : "listed"} />
              ))}
            </span>
          </span>
          <span className="muted">
            {match.missing.length > 0 && <span className="missing">Missing: {match.missing.join(", ")}. </span>}
            {match.must_from_work} shown in a job or project
            {match.nice_total > 0 && ` · ${match.nice_met} of ${match.nice_total} nice-to-haves`}
          </span>
          <span className="see-why">{open ? "Hide details ▴" : "See why ▾"}</span>
        </button>
        <div className="decisions" role="group" aria-label={`Decision for ${person.name}`}>
          {DECISIONS.map(([value, label]) => (
            <button
              key={value} className={`decision decision-${value}`} aria-pressed={person.status === value}
              onClick={() => save({ status: person.status === value ? "new" : value })}
            >
              {label}
            </button>
          ))}
        </div>
      </div>

      {open && (
        <div className="applicant-details">
          <p className="contact">
            {person.email && <a href={`mailto:${person.email}`}>{person.email}</a>}
            {person.phone && <span>{person.phone}</span>}
            {/^https:\/\//.test(person.linkedin_url) && <a href={person.linkedin_url} target="_blank" rel="noreferrer">LinkedIn</a>}
            {/^https:\/\//.test(person.github_url) && <a href={person.github_url} target="_blank" rel="noreferrer">GitHub</a>}
            {person.education && <span className="muted">{person.education}</span>}
          </p>
          <div className="proof-columns">
            <SkillProof title="Must-have" skills={match.must_have} />
            <SkillProof title="Nice-to-have" skills={match.nice_to_have} />
          </div>
          <label className="form-label" htmlFor={`notes-${person.id}`}>Notes</label>
          <textarea
            id={`notes-${person.id}`} className="text-input" rows={2} maxLength={2000} value={notes}
            placeholder="Only you can see these" onChange={(e) => setNotes(e.target.value)} onBlur={saveNotes}
          />
          <div className="actions">
            <button className="btn" onClick={toggleResume}>{resume ? "Hide resume text" : "Show resume text"}</button>
            <button className="btn btn-danger" onClick={remove}>Remove</button>
          </div>
          {resume && <pre className="resume-text">{resume}</pre>}
        </div>
      )}
    </li>
  );
}

export default Applicant;
