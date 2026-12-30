import JobForm from "./JobForm";
import JobPage from "./JobPage";
import JobsPage from "./JobsPage";

const goTo = (page) => { window.location.hash = `#/jobs${page ? `/${page}` : ""}`; };

/** `address` is the part after the #: /jobs, /jobs/new or /jobs/12. */
function RecruiterApp({ page: address }) {
  const page = address.match(/^#\/jobs\/(new|\d+)$/)?.[1];
  if (page === "new") return <JobForm onCancel={() => goTo("")} onSaved={(job) => goTo(job.id)} />;
  if (page) return <JobPage key={page} jobId={page} />;
  return <JobsPage />;
}

export default RecruiterApp;
