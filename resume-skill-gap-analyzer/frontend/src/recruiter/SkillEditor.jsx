import { useState } from "react";

const GROUPS = [
  { mustHave: true, title: "Must-have", hint: "Decides the ranking", move: "Make nice-to-have" },
  { mustHave: false, title: "Nice-to-have", hint: "Used to separate close matches", move: "Make must-have" },
];

/** Lets the recruiter decide which skills matter. `skills` is [{name, must_have}]. */
function SkillEditor({ skills, onChange }) {
  const [drafts, setDrafts] = useState({ true: "", false: "" });

  const addDraft = (mustHave) => {
    const names = drafts[mustHave].split(",").map((n) => n.trim().slice(0, 60)).filter(Boolean);
    if (!names.length) return;
    const taken = new Set(names.map((n) => n.toLowerCase()));
    onChange([
      ...skills.filter((s) => !taken.has(s.name.toLowerCase())),
      ...names.map((name) => ({ name, must_have: mustHave })),
    ]);
    setDrafts({ ...drafts, [mustHave]: "" });
  };

  return (
    <div className="skill-editor">
      {GROUPS.map(({ mustHave, title, hint, move }) => (
        <fieldset key={title} className={mustHave ? "skill-group must" : "skill-group"}>
          <legend>{title}</legend>
          <p className="muted">{hint}</p>
          <ul className="chips">
            {skills.filter((s) => s.must_have === mustHave).map((skill) => (
              <li key={skill.name} className="chip">
                {skill.name}
                <button
                  type="button" title={move} aria-label={`${skill.name}: ${move.toLowerCase()}`}
                  onClick={() => onChange(skills.map((s) => (s === skill ? { ...s, must_have: !mustHave } : s)))}
                >
                  ⇄
                </button>
                <button
                  type="button" title="Remove" aria-label={`Remove ${skill.name}`}
                  onClick={() => onChange(skills.filter((s) => s !== skill))}
                >
                  ×
                </button>
              </li>
            ))}
          </ul>
          <div className="add-skill">
            <input
              className="text-input" aria-label={`Add a ${title.toLowerCase()} skill`}
              placeholder="Add a skill" value={drafts[mustHave]}
              onChange={(e) => setDrafts({ ...drafts, [mustHave]: e.target.value })}
              onKeyDown={(e) => {
                if (e.key !== "Enter") return;
                e.preventDefault();
                addDraft(mustHave);
              }}
              onBlur={() => addDraft(mustHave)}
            />
            <button type="button" className="btn" onClick={() => addDraft(mustHave)}>Add</button>
          </div>
        </fieldset>
      ))}
    </div>
  );
}

export default SkillEditor;
