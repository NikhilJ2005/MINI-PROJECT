import { useRef, useState } from "react";
import { apiJson } from "../api";
import SkillProof, { Dots } from "../SkillProof";
import { showToast } from "../Toast";

const DECISIONS = [["shortlist", "Shortlist"], ["maybe", "Maybe"], ["reject", "Reject"]];

function Questions({ url, person, onChange, saved }) {
  const [busy, setBusy] = useState(false);
  const { questions } = person;

  if (person.status !== "shortlist") {
    return <p className="muted">Shortlist {person.name} to get interview questions.</p>;
  }

  const write = async () => {
    setBusy(true);
    try {
      await saved(); // the server must know about the shortlist first
      onChange(person.id, { questions: await apiJson(`${url}/questions`, { method: "POST" }) });
    } catch (err) {
      showToast(err.message, "error");
    } finally {
      setBusy(false);
    }
  };

  const copy = async () => {
    const text = questions.items.map((q, i) => `${i + 1}. ${q.question}\n   Listen for: ${q.listen_for}`).join("\n\n");
    try {
      await navigator.clipboard.writeText(`Interview questions for ${person.name}\n\n${text}`);
      showToast("Questions copied");
    } catch {
      showToast("Your browser blocked copying. Select the text instead.", "error");
    }
  };

  if (!questions) {
    return (
      <button className="btn btn-primary" disabled={busy} onClick={write}>
        {busy ? "Writing questions..." : "Get interview questions"}
      </button>
    );
  }
  return (
    <div className="questions">
      <h3>Interview questions</h3>
      <p className="muted">
        {questions.source === "ai"
          ? "Written by AI from this resume and job. Read them before you use them."
          : "Put together from this resume. The AI wasn't available."}
      </p>
      <ol>
        {questions.items.map((q, i) => (
          <li key={i}>
            <strong>{q.question}</strong>
            {q.listen_for && <p className="muted">Listen for: {q.listen_for}</p>}
          </li>
        ))}
      </ol>
      <button className="btn" onClick={copy}>Copy questions</button>
    </div>
  );
}

/** One person: rank, must-haves met, the decision, and the proof when opened. */
function Applicant({ jobId, person, onChange, onRanked, onRemove, comparing, onCompare }) {
  const [open, setOpen] = useState(false);
  const [notes, setNotes] = useState(person.notes);
  const [resume, setResume] = useState("");
  const { match } = person;
  const possible = match.must_have.filter((s) => !s.found && s.possible).map((s) => s.skill);
  const missing = match.missing.filter((skill) => !possible.includes(skill));
  const url = `/jobs/${jobId}/applicants/${person.id}`;

  const saving = useRef(null); // the latest save, so that later steps can wait for it

  const save = async (changes) => {
    onChange(person.id, changes); // show it at once, put it back if saving fails
    // One at a time, so that quick clicks reach the server in the order they were made.
    const request = Promise.resolve(saving.current).catch(() => {})
      .then(() => apiJson(url, { method: "PATCH", json: changes }));
    saving.current = request;
    try {
      await request;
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

  const confirmSkill = async (skill, confirmed) => {
    try {
      onRanked(await apiJson(`${url}/confirm`, { json: { skill, confirmed } }));
      showToast(confirmed ? `${skill} now counts for ${person.name}` : `${skill} no longer counts`);
    } catch (err) {
      showToast(err.message, "error");
    }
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
            <Dots skills={match.must_have} />
          </span>
          <span className="muted">
            {missing.length > 0 && <span className="missing">Missing: {missing.join(", ")}. </span>}
            {possible.length > 0 && <span className="to-check">Please check: {possible.join(", ")}. </span>}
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
          <label className="check" title="Pick 2 or 3 people to compare">
            <input
              type="checkbox" checked={comparing} disabled={!onCompare}
              onChange={() => onCompare(person.id)} aria-label={`Compare ${person.name}`}
            />
            Compare
          </label>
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
          {person.scanned && (
            <p className="note">This resume was read from a scan or photo, so some words may be wrong.</p>
          )}
          <div className="proof-columns">
            <SkillProof title="Must-have" skills={match.must_have} onConfirm={confirmSkill} />
            <SkillProof title="Nice-to-have" skills={match.nice_to_have} onConfirm={confirmSkill} />
          </div>
          <Questions url={url} person={person} onChange={onChange} saved={() => saving.current} />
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
