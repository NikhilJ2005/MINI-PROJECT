import { useEffect, useState } from "react";
import { apiJson } from "./api";

function HowItWorks() {
  const [model, setModel] = useState(null);

  useEffect(() => {
    apiJson("/how-it-works").then((r) => setModel(r.meaning_search)).catch(() => {}); // the rest of the page still helps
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

      <h2>Skills described in other words</h2>
      <p>
        &ldquo;Automated our builds and releases&rdquo; never says CI/CD. A small language model
        (all-MiniLM-L6-v2) compares the meaning of each line with short descriptions
        of {model ? model.skills : "a few dozen"} skills, and suggests lines that may fit. A suggestion
        never counts until a recruiter confirms it.
      </p>
      {model && (
        <p>
          We tested it on {model.test_lines} resume lines it had never seen, written to avoid the usual
          words. It found {model.test.found} of {model.test.to_find} skills that plain matching misses,
          and {Math.round(model.test.precision * 100)}% of its suggestions were right. We wrote those
          lines ourselves, so real resumes may give different results.
        </p>
      )}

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
        It can miss a skill described in an unusual way, it can misread a blurry scan, and it
        can&rsquo;t tell whether something is true. It never rejects anyone. A person decides.
      </p>

      <h2>GitHub</h2>
      <p>
        If a candidate gives a GitHub name, skills found there are marked as verified. Not having
        GitHub never counts against anyone, because most work code is private.
      </p>

      <h2>AI</h2>
      <p>
        A larger AI service writes tips, practice questions and interview questions. It never changes a ranking or
        adds a skill. Emails, links and phone numbers are removed before any text is sent to it.
      </p>

      <p><button className="btn" onClick={() => window.history.back()}>Back</button></p>
    </article>
  );
}

export default HowItWorks;
