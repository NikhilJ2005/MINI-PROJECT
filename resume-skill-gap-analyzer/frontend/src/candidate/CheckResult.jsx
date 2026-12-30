import { useState } from "react";
import { analysisHeaders, downloadFile } from "../api";
import SkillProof, { Dots } from "../SkillProof";
import { showToast } from "../Toast";

const names = (skills) => skills.map((s) => s.skill ?? s).join(", ");

/** The most useful changes, worst first. Worked out from the check, so it needs no AI. */
function thingsToFix(report) {
  const { must_have: must } = report.match;
  const onGithub = new Set(report.github_skills || []);
  const missing = must.filter((s) => !s.found);
  const fixes = [];
  const hidden = missing.filter((s) => onGithub.has(s.skill));
  if (hidden.length) fixes.push([`Add ${names(hidden)}`, "You have used it on GitHub, but your resume doesn't say so."]);
  const absent = missing.filter((s) => !onGithub.has(s.skill));
  if (absent.length) {
    fixes.push([`Missing: ${names(absent)}`, "If you have used it, add a line saying where. If not, start with the Learn tab."]);
  }
  const listed = must.filter((s) => s.found && !s.from_work);
  if (listed.length) {
    fixes.push([`Show where you used ${names(listed)}`, "It is only in a list right now. A line under a job or project counts for more."]);
  }
  if (!report.candidate_info?.email) {
    fixes.push(["Add your email address", "We couldn't find one, so a recruiter may not be able to reach you."]);
  }
  return fixes;
}

const search = (text) => `https://www.google.com/search?q=${encodeURIComponent(text)}`;

function Learn({ report }) {
  const plan = report.ai_learning_path?.length ? report.ai_learning_path : report.learning_path || [];
  if (!plan.length) return <p>Your resume already shows every skill this job asks for.</p>;
  return (
    <ul className="cards">
      {plan.map((item, i) => (
        <li key={i}>
          <h4>{item.skill}</h4>
          {item.suggested_path && <p>{item.suggested_path}</p>}
          {item.project_idea && <p><strong>Try building:</strong> {item.project_idea}</p>}
          {item.resources?.length > 0 && (
            <p>
              <strong>Look up:</strong>{" "}
              {item.resources.map((r, j) => {
                const name = r.name || String(r);
                // Links from the AI can be wrong, so only checked ones are used.
                return (
                  <span key={j}>
                    {j > 0 && ", "}
                    <a href={r.verified ? r.url : search(name)} target="_blank" rel="noreferrer">{name}</a>
                  </span>
                );
              })}
            </p>
          )}
          <p className="muted">
            {item.estimated_time || (item.estimated_hours && `About ${item.estimated_hours} hours to learn the basics`)}
          </p>
        </li>
      ))}
    </ul>
  );
}

function Tips({ feedback }) {
  return (
    <>
      {feedback.overall_advice && <p>{feedback.overall_advice}</p>}
      <h4>What to improve</h4>
      <ul className="bullets">{(feedback.resume_tips || []).map((tip, i) => <li key={i}>{tip}</li>)}</ul>
      {feedback.bullet_suggestions?.length > 0 && (
        <>
          <h4>Stronger versions of your lines</h4>
          <p className="muted">
            Fill in blanks such as [X] with real numbers. Leave out anything that isn&rsquo;t true for you.
          </p>
          <ul className="bullets">{feedback.bullet_suggestions.map((line, i) => <li key={i}>{line}</li>)}</ul>
        </>
      )}
      {feedback.keyword_suggestions?.length > 0 && (
        <>
          <h4>Words this role looks for</h4>
          <p className="muted">Add them only if you have used them.</p>
          <ul className="chips">{feedback.keyword_suggestions.map((word, i) => <li key={i} className="chip">{word}</li>)}</ul>
        </>
      )}
    </>
  );
}

function CheckResult({ report, onBack }) {
  const { match } = report;
  const verified = [...match.must_have, ...match.nice_to_have].filter(
    (s) => s.found && (report.github_skills || []).includes(s.skill));
  const fixes = thingsToFix(report);
  const noAi = <p className="muted">The AI couldn&rsquo;t write this part just now. Everything else is complete.</p>;
  const tabs = [
    ["skills", "Your skills", (
      <>
        <p className="muted">This is the same check a recruiter sees.</p>
        <div className="proof-columns">
          <SkillProof title="Must-have" skills={match.must_have} />
          <SkillProof title="Nice-to-have" skills={match.nice_to_have} />
        </div>
        {verified.length > 0 && <p><strong>Verified on your GitHub:</strong> {names(verified)}</p>}
      </>
    )],
    ["tips", "Improve it", report.ai_feedback ? <Tips feedback={report.ai_feedback} /> : noAi],
    ["practise", "Practise", report.ai_interview_questions?.length ? (
      <ul className="cards">
        {report.ai_interview_questions.map((q, i) => (
          <li key={i}>
            <p><strong>{q.question}</strong></p>
            {q.prep_hint && <p className="muted">Prepare: {q.prep_hint}</p>}
          </li>
        ))}
      </ul>
    ) : noAi],
    ["learn", "Learn", <Learn key="learn" report={report} />],
  ];
  const [tab, setTab] = useState("skills");

  return (
    <>
      <p><button className="btn-link" onClick={onBack}>← Check another job or resume</button></p>
      <section className="panel">
        <p className="muted">{report.candidate_info?.name}{report.candidate_info?.name && " · "}{report.target_role}</p>
        <h1>
          Your resume shows {match.must_met} of {match.must_total} must-haves <Dots skills={match.must_have} />
        </h1>
        {match.nice_total > 0 && <p>It also shows {match.nice_met} of {match.nice_total} nice-to-haves.</p>}
        {report.warnings?.map((text) => <p key={text} className="muted">{text}</p>)}

        <h2>{fixes.length ? "Fix these first" : "Nothing urgent to fix"}</h2>
        {fixes.length ? (
          <ol className="fixes">
            {fixes.map(([what, why]) => <li key={what}><strong>{what}</strong><br />{why}</li>)}
          </ol>
        ) : <p>Every must-have is backed by a job or project. Have a look at the tips to make it stronger.</p>}
        <div className="actions">
          <button
            className="btn"
            onClick={() => downloadFile(
              `/export/pdf/${report.analysis_id}`, "resume-check.pdf", analysisHeaders(report.access_token)
            ).catch((err) => showToast(err.message, "error"))}
          >
            Download as PDF
          </button>
        </div>
      </section>

      <section className="panel">
        <div className="filters" role="tablist">
          {tabs.map(([id, label]) => (
            <button key={id} id={`tab-${id}`} role="tab" className="filter" aria-selected={tab === id} onClick={() => setTab(id)}>
              {label}
            </button>
          ))}
        </div>
        <div className="tab-body" role="tabpanel" aria-labelledby={`tab-${tab}`}>
          {tabs.find(([id]) => id === tab)[2]}
        </div>
      </section>
    </>
  );
}

export default CheckResult;
