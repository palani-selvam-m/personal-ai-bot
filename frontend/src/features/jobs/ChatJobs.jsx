import { useEffect, useState } from "react";
import { apiGet } from "../../shared/api/client.js";
import Loader from "../../shared/components/Loader.jsx";
import JobCard from "./JobCard.jsx";

// The cards under an answer: `items` just prepared, or for a reopened chat only their `ids`.
export default function ChatJobs({ items = [], ids, jobs }) {
  const [own, setOwn] = useState(items);
  const [error, setError] = useState("");
  const [loaded, setLoaded] = useState(items.length > 0);
  const query = (ids ?? items.map((j) => j.id)).map((id) => `ids=${id}`).join("&");
  const { items: all, refresh } = jobs;

  // Read again whenever the follow-ups were: one may have been started or stopped elsewhere.
  useEffect(() => {
    let current = true;
    apiGet(`/jobs?${query}`)
      .then((d) => {
        if (!current) return;
        setOwn(d.items);
        setLoaded(true);
        setError("");
      })
      .catch((e) => current && setError(e.message));
    return () => {
      current = false;
    };
  }, [query, all]);

  return (
    <>
      {!loaded && !error && <Loader label="Reading the follow-ups" />}
      {own.map((job) => (
        <JobCard key={job.id} job={job} onChange={refresh} />
      ))}
      {error && <p className="notice error">{error}</p>}
    </>
  );
}
