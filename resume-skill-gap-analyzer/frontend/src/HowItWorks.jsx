import { useEffect, useState } from "react";
import { apiJson } from "./api";

function HowItWorks() {
  const [ml, setMl] = useState(null);

  useEffect(() => {
    apiJson("/how-it-works").then(setMl).catch(() => {}); // the rest of the page still helps
  }, []);

  return (
    <article className="panel how-it-works">
      <h1>How it works</h1>

      <h2>Reading a resume</h2>
      <p>
        The app turns the file into text and looks for each skill, including other names for it, such
        as &ldquo;k8s&rdquo; for Kubernetes. It uses the headings to tell real jobs and projects apart
        from a list of skills. Some skills prove others: Django proves Python.
      </p>

      <h2>Ranking people</h2>
      <ol>
        <li>How many must-haves the resume shows</li>
        <li>How many of those appear in a job or project, not only in a list</li>
        <li>How many nice-to-haves it shows</li>
      </ol>
      <p>
        There is no hidden score. The same resume always gets the same result, and candidates see the
        same check that recruiters see.
      </p>

      <h2>What it can&rsquo;t do</h2>
      <p>
        It can&rsquo;t read scanned pages, it can miss a skill described in an unusual way, and it
        can&rsquo;t tell whether something is true. It never rejects anyone. A person decides.
      </p>

      <h2>GitHub</h2>
      <p>
        If a candidate gives a GitHub name, skills found there are marked as verified. Not having
        GitHub never counts against anyone, because most work code is private.
      </p>

      <h2>AI</h2>
      <p>
        AI writes tips, practice questions and interview questions. It never changes a ranking or
        adds a skill. Emails, links and phone numbers are removed before any text is sent to it.
      </p>

      {ml && (
        <>
          <h2>Machine learning</h2>
          <p>
            Two models run on the candidate side: Logistic Regression ({ml.lr_accuracy}% agreement with
            its training rules) and a Decision Tree ({ml.dt_accuracy}%). They are part of this project
            as a study, and they don&rsquo;t change any result you see.
          </p>
          <p>
            They were trained on simulated candidate profiles with labels from hand-written rules. The
            percentages show how well they learned those rules, not how well they predict good hires.
          </p>
          <p className="muted">What the Decision Tree looks at most:</p>
          <ul className="feature-bars">
            {ml.top_features.map(([name, value]) => (
              <li key={name}>
                <span>{name.replace(/_/g, " ")}</span>
                <progress value={value} max={ml.top_features[0][1]} />
                <span>{Math.round(value * 100)}%</span>
              </li>
            ))}
          </ul>
        </>
      )}
      <p><button className="btn" onClick={() => window.history.back()}>Back</button></p>
    </article>
  );
}

export default HowItWorks;
