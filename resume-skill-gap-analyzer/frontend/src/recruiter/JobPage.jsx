import { useCallback, useEffect, useState } from "react";
import { apiJson, downloadFile } from "../api";
import { showToast } from "../Toast";
import Applicant from "./Applicant";
import Compare from "./Compare";
import JobForm from "./JobForm";
import ResumeDrop from "./ResumeDrop";

const MAX_COMPARE = 3;
const FILTERS = [["all", "Everyone"], ["new", "Not decided"], ["shortlist", "Shortlist"], ["maybe", "Maybe"], ["reject", "Rejected"]];

function JobPage({ jobId }) {
  const [data, setData] = useState(null); // {job, applicants}
  const [error, setError] = useState("");
  const [filter, setFilter] = useState("all");
  const [editing, setEditing] = useState(false);
  const [picked, setPicked] = useState([]); // ids to compare
  const [comparing, setComparing] = useState(false);

  const load = useCallback(
    () => apiJson(`/jobs/${jobId}`).then(setData).catch((err) => setError(err.message)),
    [jobId]
  );
  useEffect(() => { load(); }, [load]);

  if (error) return <div className="error-message" role="alert">{error} <a href="#/jobs">Back to your jobs</a></div>;
  if (!data) return <div className="tab-loading">Loading...</div>;
  const { job, applicants } = data;

  const change = (id, changes) => setData((d) => ({
    ...d, applicants: d.applicants.map((a) => (a.id === id ? { ...a, ...changes } : a)),
  }));
  const togglePicked = (id) =>
    setPicked((ids) => (ids.includes(id) ? ids.filter((i) => i !== id) : [...ids, id]));
  const pickedPeople = applicants.filter((a) => picked.includes(a.id));
  const count = (status) => applicants.filter((a) => status === "all" || a.status === status).length;
  const shown = applicants.filter((a) => filter === "all" || a.status === filter);

  const download = (only) =>
    downloadFile(`/jobs/${job.id}/export?only=${only}`, `${only}.xlsx`).catch((err) => showToast(err.message, "error"));

  const deleteJob = async () => {
    if (!window.confirm(`Delete "${job.title}" and its ${applicants.length} resumes? This can't be undone.`)) return;
    try {
      await apiJson(`/jobs/${job.id}`, { method: "DELETE" });
      window.location.hash = "#/jobs";
    } catch (err) {
      showToast(err.message, "error");
    }
  };

  return (
    <>
      <p><a href="#/jobs">← All jobs</a></p>
      {editing ? (
        <JobForm job={job} onCancel={() => setEditing(false)} onSaved={(saved) => { setData(saved); setEditing(false); }} />
      ) : (
        <section className="panel job-header">
          <div>
            <h1>{job.title}</h1>
            {job.is_sample && <p className="muted">This job came with made-up applicants, so you can try everything safely.</p>}
            <ul className="chips">
              {job.skills.map((s) => (
                <li key={s.name} className={s.must_have ? "chip must" : "chip"}>{s.name}</li>
              ))}
            </ul>
            <p className="muted">Blue skills are must-haves.</p>
          </div>
          <div className="actions">
            <button className="btn" onClick={() => setEditing(true)}>Edit skills</button>
            <button className="btn btn-danger" onClick={deleteJob}>Delete job</button>
          </div>
        </section>
      )}

      {comparing && pickedPeople.length > 1 && (
        <Compare people={pickedPeople} onClose={() => setComparing(false)} />
      )}

      <ResumeDrop jobId={job.id} onAdded={load} />

      {applicants.length > 0 && (
        <section className="panel" aria-label="Applicants">
          <h2 className="visually-hidden">Applicants</h2>
          <div className="list-header">
            <div className="filters" role="group" aria-label="Show">
              {FILTERS.map(([value, label]) => (
                <button key={value} className="filter" aria-pressed={filter === value} onClick={() => setFilter(value)}>
                  {label} <span>{count(value)}</span>
                </button>
              ))}
            </div>
            <div className="actions">
              <button className="btn" disabled={!count("shortlist")} onClick={() => download("shortlist")}>
                Download shortlist
              </button>
              <button className="btn" onClick={() => download("all")}>Download everyone</button>
            </div>
          </div>
          <p className="muted ranking-note">
            Ranked by must-haves met, then by how many of those show up in a job or project, then by
            nice-to-haves. It reads words, not people, so check the proof before you decide.
          </p>
          <ol className="applicants">
            {shown.map((person) => (
              <Applicant
                key={person.id} jobId={job.id} person={person} onChange={change}
                onRemove={load} onRanked={setData} comparing={picked.includes(person.id)}
                onCompare={picked.includes(person.id) || picked.length < MAX_COMPARE ? togglePicked : null}
              />
            ))}
          </ol>
          {!shown.length && <p className="muted">Nobody here yet.</p>}
          {pickedPeople.length > 0 && !comparing && (
            <div className="compare-bar">
              <span>{pickedPeople.map((p) => p.name).join(", ")}</span>
              <button
                className="btn btn-primary" disabled={pickedPeople.length < 2}
                onClick={() => { setComparing(true); window.scrollTo(0, 0); }}
              >
                {pickedPeople.length < 2 ? "Pick one more to compare" : `Compare ${pickedPeople.length} people`}
              </button>
              <button className="btn" onClick={() => setPicked([])}>Clear</button>
            </div>
          )}
        </section>
      )}
    </>
  );
}

export default JobPage;
