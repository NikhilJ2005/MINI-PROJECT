const KINDS = {
  used: { icon: "✓", label: "Used in a job or project" },
  listed: { icon: "○", label: "Only mentioned" },
  possible: { icon: "?", label: "Possible match, worded differently" },
  missing: { icon: "✕", label: "Not found" },
};

// eslint-disable-next-line react-refresh/only-export-components
export const proofKind = (skill) => {
  if (!skill.found) return skill.possible ? "possible" : "missing";
  return skill.from_work ? "used" : "listed";
};

/**
 * One result: the icon, what it means, and the resume line behind it. With `onConfirm`,
 * a possible match gets a button to count it.
 */
export function Proof({ skill, showName = true, onConfirm }) {
  const kind = proofKind(skill);
  const line = skill.line || skill.possible?.line;
  return (
    <>
      <p className={`proof-${kind}`}>
        <span className="proof-icon" aria-hidden="true">{KINDS[kind].icon}</span>
        {showName && <><strong>{skill.skill}</strong>{" "}</>}
        <span className="muted">
          {skill.confirmed ? "Counted by you" : KINDS[kind].label}{skill.via && ` (through ${skill.via})`}
        </span>
      </p>
      {line && <blockquote>{line}</blockquote>}
      {onConfirm && skill.possible && (
        <p className="confirm">
          {skill.confirmed ? (
            <button className="btn-link" onClick={() => onConfirm(skill.skill, false)}>Don&rsquo;t count it</button>
          ) : (
            <button className="btn" onClick={() => onConfirm(skill.skill, true)}>Yes, count it as {skill.skill}</button>
          )}
        </p>
      )}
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

function SkillProof({ title, skills, onConfirm }) {
  if (!skills.length) return null;
  return (
    <div>
      <h3>{title}</h3>
      <ul className="proof">
        {skills.map((s) => <li key={s.skill}><Proof skill={s} onConfirm={onConfirm} /></li>)}
      </ul>
    </div>
  );
}

export default SkillProof;
