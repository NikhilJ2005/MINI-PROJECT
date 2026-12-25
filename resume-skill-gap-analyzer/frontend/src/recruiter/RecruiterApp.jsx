import { useEffect, useState } from "react";
import Header from "../Header";
import JobForm from "./JobForm";
import JobPage from "./JobPage";
import JobsPage from "./JobsPage";
import "../cssFile/Recruiter.css";

// The address bar holds the page (#/jobs, #/jobs/new, #/jobs/12), so the back
// button and refresh work.
const pageFromAddress = () => window.location.hash.match(/^#\/jobs\/(new|\d+)$/)?.[1] || "";
const goTo = (page) => { window.location.hash = `#/jobs${page ? `/${page}` : ""}`; };

function RecruiterApp() {
  const [page, setPage] = useState(pageFromAddress);

  useEffect(() => {
    const handleChange = () => {
      setPage(pageFromAddress());
      window.scrollTo(0, 0);
    };
    window.addEventListener("hashchange", handleChange);
    return () => window.removeEventListener("hashchange", handleChange);
  }, []);

  return (
    <>
      <Header />
      <main className="container main-content recruiter">
        {page === "new" && <JobForm onCancel={() => goTo("")} onSaved={(job) => goTo(job.id)} />}
        {page === "" && <JobsPage />}
        {page && page !== "new" && <JobPage key={page} jobId={page} />}
      </main>
    </>
  );
}

export default RecruiterApp;
