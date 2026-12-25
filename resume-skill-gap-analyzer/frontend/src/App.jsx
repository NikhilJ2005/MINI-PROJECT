import { lazy, Suspense } from "react";
import { useUserRole } from "./UserRoleContext";
import RoleSelector from "./RoleSelector";
import ErrorBoundary from "./ErrorBoundary";
import ToastContainer from "./Toast";
import "./cssFile/App.css";

const CandidateApp = lazy(() => import("./CandidateApp"));
const RecruiterApp = lazy(() => import("./recruiter/RecruiterApp"));

function App() {
  const { userRole } = useUserRole();
  if (!userRole) return <RoleSelector />;
  return (
    <>
      <ErrorBoundary>
        <Suspense fallback={<div className="tab-loading">Loading...</div>}>
          {userRole === "recruiter" ? <RecruiterApp /> : <CandidateApp />}
        </Suspense>
      </ErrorBoundary>
      <ToastContainer />
    </>
  );
}

export default App;
