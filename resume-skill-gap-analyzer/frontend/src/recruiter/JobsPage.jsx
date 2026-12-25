import { useEffect, useState } from "react";
import { apiJson } from "../api";
import { endWorkspace } from "../session";
import { showToast } from "../Toast";

function JobsPage() {
  const [data, setData] = useState(null); // {jobs, expires_at}
  const [error, setError] = useState("");

  useEffect(() => {
    apiJson("/jobs").then(setData).catch((err) => setError(err.message));
  }, []);

  const deleteEverything = async () => {
    if (!window.confirm("Delete all your jobs, resumes and notes now? This can't be undone.")) return;
    try {
      await apiJson("/workspace", { method: "DELETE" });
      endWorkspace("Everything was deleted.");
    } catch (err) {
      showToast(err.message, "error");
    }
  };

  if (error) return <div className="error-message" role="alert">{error}</div>;
  if (!data) return <div className="tab-loading">Loading...</div>;

  return (
    <>
      <div className="list-header">
        <h1>Your jobs</h1>
        <a className="btn btn-primary" href="#/jobs/new">+ New job</a>
      </div>
      {data.jobs.length === 0 && (
        <div className="panel"><p>No jobs yet. Create one, then add resumes to it.</p></div>
      )}
      <ul className="job-list">
        {data.jobs.map((job) => (
          <li key={job.id}>
            <a className="panel job-card" href={`#/jobs/${job.id}`}>
              <h2>{job.title}</h2>
              <p>
                <strong>{job.applicant_count}</strong> {job.applicant_count === 1 ? "applicant" : "applicants"}
                {" · "}<strong>{job.shortlisted_count}</strong> shortlisted
                {" · "}<strong>{job.new_count}</strong> not decided
              </p>
              <p className="muted">
                Must have: {job.skills.filter((s) => s.must_have).map((s) => s.name).join(", ")}
              </p>
            </a>
          </li>
        ))}
      </ul>
      <p className="muted privacy">
        Only this browser can open these jobs. Everything is deleted on{" "}
        {new Date(data.expires_at * 1000).toLocaleDateString([], { day: "numeric", month: "long" })}.{" "}
        <button className="btn-link danger" onClick={deleteEverything}>Delete everything now</button>
      </p>
    </>
  );
}

export default JobsPage;
