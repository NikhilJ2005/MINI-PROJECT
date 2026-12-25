import "./cssFile/ScoreCard.css";
function ScoreCard({ report }) {
    const score = Math.min(100, Math.round(report?.executive_summary?.match_score ?? report?.skill_breakdown?.match_score ?? 0));
    const label = report?.executive_summary?.match_label ?? "";
    const targetRole = report?.target_role ?? "";
    const candidateName = report.candidate_info?.name || report.executive_summary?.candidate_name || "";
    let colour;
    if (score >= 75) {
        colour = "var(--color-excellent)";
    } else if (score >= 50) {
        colour = "var(--color-good)";
    } else if (score >= 25) {
        colour = "var(--color-fair)";
    } else {
        colour = "var(--color-poor)";
    }
    return (
        <div className="score-card">
            {candidateName && (
                <h1 className="candidate-name">{candidateName}</h1>
            )}
            <h2 className="section-title">
                Match Score{report?.executive_summary?.score_basis === "resume_only" && " (resume only)"}
            </h2>
            <div className="score-display">
                <div className="score-circle" style={{ borderColor: colour }}>
                    <span className="score-value" style={{ color:colour }}>
                        {score}
                    </span>
                    <span className="score-percent">%</span>
                </div>
                <p className="score-label" style={{ color:colour }}>
                    {label}
                </p>
            </div>
            <p className="target-display">Target: <strong>{targetRole}</strong></p>
        </div>
    )
}
export default ScoreCard;
