import "./cssFile/InputSection.css";
import ResumeUpload from "./ResumeUpload";
import GithubUpload from "./GithubUpload";
import Role from "./Role";
import { useState, useEffect, useRef } from "react";
import { apiJson } from "./api";
import { getMyRoles, rememberAnalysis } from "./session";
import { useUserRole } from "./UserRoleContext";

function InputSection({onError,onAnalyze,obtainedReport}) {
    const [resumeFile, setResumeFile] = useState(null);
    const [gitHubUserName, setGitHubUserName] = useState("");
    const [targetRole, setTargetRole] = useState("");
    const [loading, setLoading] = useState(false);
    const { userRole } = useUserRole();
    const formRef = useRef(null);

    // Ctrl+Enter shortcut to submit
    useEffect(() => {
        const handleKeyDown = (e) => {
            if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
                e.preventDefault();
                formRef.current?.requestSubmit();
            }
        };
        window.addEventListener("keydown", handleKeyDown);
        return () => window.removeEventListener("keydown", handleKeyDown);
    }, []);

    const handleSubmit = async (e) => {
        e.preventDefault();
        if (loading) return;
        onError("");
        if (!resumeFile) {
            onError("Please upload a resume file (.pdf, .docx or .txt).");
            return;
        }
        // GitHub username is optional — backend can auto-detect from resume
        if (!targetRole) {
            onError("Please select a target role.");
            return;
        }
        const formData = new FormData();
        formData.append("resume_file", resumeFile);
        formData.append("github_username", gitHubUserName);
        formData.append("target_role", targetRole);
        const customRole = userRole === "candidate" && getMyRoles()[targetRole];
        if (customRole) formData.append("custom_role", JSON.stringify(customRole));
        setLoading(true);
        onAnalyze(true);
        try {
            const report = await apiJson("/analyze", { method: "POST", body: formData });
            if (userRole === "candidate") rememberAnalysis(report, resumeFile.name);
            obtainedReport(report);
        } catch (err) {
            onError("Analysis failed: " + err.message);
        } finally {
            setLoading(false);
            onAnalyze(false);
        }
    };
    return (
        <form onSubmit={handleSubmit} ref={formRef}>
            <h2 className="section-title">Analyze Your Profile</h2>
            <div className="upload_div">
            <ResumeUpload onFileSelect={setResumeFile}/>
          </div>

            <div className="github_div">
            <GithubUpload onUserNameEnter={setGitHubUserName}/>
          </div>

            <div className="role_div">
            <Role onTargetSet={setTargetRole}/>
          </div>

            <button type="submit" className="submit-btn" disabled={loading}>
                {loading ? "Analyzing..." : "Analyze Skill Gaps"}
            </button>
        </form>
    );
}

export default InputSection;
