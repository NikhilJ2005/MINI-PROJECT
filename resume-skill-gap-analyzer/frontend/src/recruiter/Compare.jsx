import { useState } from "react";
import { Proof, proofKind } from "../SkillProof";

/** Two or three people side by side, one row for each skill. */
function Compare({ people, onClose }) {
  const [onlyDifferent, setOnlyDifferent] = useState(false);

  const rows = ["must_have", "nice_to_have"].flatMap((key) =>
    people[0].match[key].map((_, i) => {
      const cells = people.map((p) => p.match[key][i]);
      return { key, skill: cells[0].skill, cells, same: new Set(cells.map(proofKind)).size === 1 };
    })
  );
  const shown = rows.filter((r) => !onlyDifferent || !r.same);

  return (
    <section className="panel" aria-label="Compare people">
      <div className="list-header">
        <h2>Compare</h2>
        <div className="actions">
          <label className="check">
            <input type="checkbox" checked={onlyDifferent} onChange={(e) => setOnlyDifferent(e.target.checked)} />
            Only show differences
          </label>
          <button className="btn" onClick={onClose}>Close</button>
        </div>
      </div>
      <div className="table-scroll">
        <table className="compare">
          <thead>
            <tr>
              <th scope="col">Skill</th>
              {people.map((p) => (
                <th scope="col" key={p.id}>
                  {p.name}
                  <span className="muted">
                    Rank {p.rank} · {p.match.must_met} of {p.match.must_total} must-haves
                  </span>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {shown.map((row) => (
              <tr key={row.skill} className={row.same ? "" : "differs"}>
                <th scope="row">
                  {row.skill}
                  <span className="muted">{row.key === "must_have" ? "Must-have" : "Nice-to-have"}</span>
                </th>
                {row.cells.map((cell, i) => <td key={people[i].id}><Proof skill={cell} showName={false} /></td>)}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {!shown.length && <p>No differences: these people show the same skills in the same way.</p>}
    </section>
  );
}

export default Compare;
