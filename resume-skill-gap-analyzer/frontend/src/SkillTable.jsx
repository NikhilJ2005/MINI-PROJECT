import "./cssFile/SkillTable.css";

function SkillTable({ title, analysis }) {
    if (!analysis) return null;

    return (
        <div className="card">
            <h3>{title}</h3>
            <div className="table-container">
                <table className="skill-table">
                    <thead>
                        <tr>
                            <th>Skill</th>
                            <th>Status</th>
                            <th>In Resume</th>
                            <th>On GitHub</th>
                        </tr>
                    </thead>
                    <tbody>
                        {analysis.map((item, index) => (
                            <tr key={index}>
                                <td>{item.skill}</td>
                                <td>
                                    <span
                                        className={`status-pill status-${item.status}`}
                                        title={getStatusTooltip(item.status)}
                                    >
                                        <span className="status-icon">{getStatusIcon(item.status)}</span>
                                        {formatStatus(item.status)}
                                    </span>
                                </td>
                                <td className="check-cell">
                                    {item.in_resume ? (
                                        <span className="indicator indicator-yes">&#10003;</span>
                                    ) : (
                                        <span className="indicator indicator-no">&#10007;</span>
                                    )}
                                </td>
                                <td className="check-cell">
                                    {item.in_github ? (
                                        <span className="indicator indicator-yes">&#10003;</span>
                                    ) : (
                                        <span className="indicator indicator-no">&#10007;</span>
                                    )}
                                </td>
                            </tr>
                        ))}
                    </tbody>
                </table>
            </div>
        </div>
    );
}

function getStatusIcon(status) {
    switch (status) {
        case "strong": return "✓";
        case "claimed_only": return "◐";
        case "demonstrated_only": return "◑";
        case "unclaimed": return "◈";
        case "missing": return "✕";
        default: return "?";
    }
}

function getStatusTooltip(status) {
    switch (status) {
        case "strong": return "On your resume, and backed up by your GitHub";
        case "claimed_only": return "On your resume. Counts in full.";
        case "demonstrated_only": return "Found on GitHub but not listed on resume";
        case "unclaimed": return "On your GitHub but not on your resume. Add it so it counts.";
        case "missing": return "Not found in resume or GitHub — skill gap";
        default: return "";
    }
}

function formatStatus(status) {
    switch (status) {
        case "strong": return "Verified";
        case "claimed_only": return "On resume";
        case "missing": return "Missing";
        case "demonstrated_only": return "GitHub only";
        case "unclaimed": return "Add to resume";
        default: return status;
    }
}

export default SkillTable;
