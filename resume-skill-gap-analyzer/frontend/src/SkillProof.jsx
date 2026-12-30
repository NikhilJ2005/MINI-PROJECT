const KINDS = {
  used: { icon: "✓", label: "Used in a job or project" },
  listed: { icon: "○", label: "Only mentioned" },
  missing: { icon: "✕", label: "Not found" },
};

// eslint-disable-next-line react-refresh/only-export-components
export const proofKind = (skill) => (!skill.found ? "missing" : skill.from_work ? "used" : "listed");

/** One result: the icon, what it means, and the resume line behind it. */
export function Proof({ skill, showName = true }) {
  const kind = proofKind(skill);
  return (
    <>
      <p className={`proof-${kind}`}>
        <span className="proof-icon" aria-hidden="true">{KINDS[kind].icon}</span>
        {showName && <><strong>{skill.skill}</strong>{" "}</>}
        <span className="muted">{KINDS[kind].label}{skill.via && ` (through ${skill.via})`}</span>
      </p>
      {skill.line && <blockquote>{skill.line}</blockquote>}
    </>
  );
}

/** A row of dots, one for each must-have. */
export function Dots({ skills }) {
  return (
    <span className="dots" aria-hidden="true">
      {skills.map((s) => <i key={s.skill} className={proofKind(s)} />)}
    </span>
  );
}

function SkillProof({ title, skills }) {
  if (!skills.length) return null;
  return (
    <div>
      <h3>{title}</h3>
      <ul className="proof">
        {skills.map((s) => <li key={s.skill}><Proof skill={s} /></li>)}
      </ul>
    </div>
  );
}

export default SkillProof;
