import { useRef, useState } from "react";
import { apiJson } from "../api";
import { MAX_FILES, readFiles } from "./readFiles";

const AT_ONCE = 3;

/** Uploads resumes a few at a time, so progress is real and one bad file can't stop the rest. */
function ResumeDrop({ jobId, onAdded }) {
  const input = useRef(null);
  const [dragging, setDragging] = useState(false);
  const [progress, setProgress] = useState(null); // {done, total}
  const [summary, setSummary] = useState(null); // {added, updated, problems}

  const upload = async (picked) => {
    if (progress || !picked.length) return;
    setSummary(null);
    setProgress({ done: 0, total: 0 });
    const { resumes, skipped } = await readFiles(picked);
    const result = { added: 0, updated: 0, problems: skipped };
    setProgress({ done: 0, total: resumes.length });

    const queue = [...resumes];
    const worker = async () => {
      for (let file = queue.shift(); file; file = queue.shift()) {
        const body = new FormData();
        body.append("resume", file);
        try {
          const saved = await apiJson(`/jobs/${jobId}/applicants`, { method: "POST", body });
          result[saved.updated ? "updated" : "added"] += 1;
        } catch (err) {
          result.problems.push({ name: file.name, reason: err.message });
        }
        setProgress((p) => ({ ...p, done: p.done + 1 }));
      }
    };
    await Promise.all(Array.from({ length: AT_ONCE }, worker));
    setProgress(null);
    setSummary(result);
    if (result.added || result.updated) onAdded();
  };

  return (
    <section className="panel">
      <div
        className={`drop-zone ${dragging ? "dragging" : ""}`}
        onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDragging(false);
          upload([...e.dataTransfer.files]);
        }}
      >
        {progress ? (
          <div role="status">
            <p><strong>Reading resumes: {progress.done} of {progress.total}</strong></p>
            <progress value={progress.done} max={progress.total || 1} />
          </div>
        ) : (
          <>
            <p><strong>Drop resumes here</strong></p>
            <p className="muted">PDF, Word, text, scans and photos, or a ZIP of them. Up to {MAX_FILES} at a time.</p>
            <button type="button" className="btn btn-primary" onClick={() => input.current.click()}>
              Choose files
            </button>
          </>
        )}
        <input
          ref={input} type="file" multiple hidden accept=".pdf,.docx,.txt,.png,.jpg,.jpeg,.zip" aria-label="Resume files"
          onChange={(e) => {
            upload([...e.target.files]);
            e.target.value = "";
          }}
        />
      </div>
      {summary && (
        <div className="upload-summary" role="status">
          <p>
            <strong>{summary.added} added</strong>
            {summary.updated > 0 && `, ${summary.updated} replaced with a newer resume`}
            {summary.problems.length > 0 && `, ${summary.problems.length} not added:`}
          </p>
          {summary.problems.length > 0 && (
            <ul>{summary.problems.map((p, i) => <li key={i}><strong>{p.name}</strong>: {p.reason}</li>)}</ul>
          )}
        </div>
      )}
    </section>
  );
}

export default ResumeDrop;
