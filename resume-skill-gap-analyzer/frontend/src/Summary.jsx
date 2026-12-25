import "./cssFile/Summary.css";
function Summary({summary}){
    const cards=[
        {value:summary.total_resume_skills,label:"Resume Skills"},
        {value:summary.missing_critical_skills,label:"Missing Critical Skills"},
    ];
    if (summary.score_basis !== "resume_only") {
        cards.push({value:summary.total_github_skills,label:"GitHub Skills"});
        cards.push({value:Math.round(summary?.proof_rate ?? 0) + "%",label:"Skills Verified on GitHub"});
    }
    return(
        <div className="summary-grid">
            {cards.map((card,index)=>(
                <div className="summary-card" key={index}>
                    <div className="stat-value">{card.value}</div>
                    <div className="stat-label">{card.label}</div>
                </div>
            ))}
        </div>
    );
}
export default Summary;
