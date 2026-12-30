import { lazy, Suspense, useEffect, useState } from "react";
import { useUserRole } from "./UserRoleContext";
import RoleSelector from "./RoleSelector";
import Header from "./Header";
import ErrorBoundary from "./ErrorBoundary";
import ToastContainer from "./Toast";
import "./cssFile/App.css";
import "./cssFile/Workspace.css";

const CandidateApp = lazy(() => import("./candidate/CandidateApp"));
const RecruiterApp = lazy(() => import("./recruiter/RecruiterApp"));
const HowItWorks = lazy(() => import("./HowItWorks"));

function App() {
  const { userRole } = useUserRole();
  useEffect(() => {
    document.title = userRole === "recruiter" ? "Your jobs | SkillSync"
      : userRole === "candidate" ? "Check your resume | SkillSync" : "SkillSync: see who fits the job, and why";
  }, [userRole]);
  // The address bar holds the page, so the back button and refresh work.
  const [page, setPage] = useState(window.location.hash);

  useEffect(() => {
    const handleChange = () => {
      setPage(window.location.hash);
      window.scrollTo(0, 0);
    };
    window.addEventListener("hashchange", handleChange);
    return () => window.removeEventListener("hashchange", handleChange);
  }, []);

  if (!userRole) return <RoleSelector />;
  const explaining = page === "#/how-it-works";
  return (
    <>
      <Header />
      <main className="container main-content workspace">
        <ErrorBoundary key={userRole === "recruiter" ? page : userRole}>
          <Suspense fallback={<div className="tab-loading">Loading...</div>}>
            {explaining && <HowItWorks />}
            {!explaining && userRole === "recruiter" && <RecruiterApp page={page} />}
            {/* Kept while explaining, so a finished check isn't lost. */}
            {userRole === "candidate" && <div hidden={explaining}><CandidateApp /></div>}
          </Suspense>
        </ErrorBoundary>
      </main>
      <ToastContainer />
    </>
  );
}

export default App;
