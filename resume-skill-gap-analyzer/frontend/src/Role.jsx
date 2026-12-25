import { useState, useEffect } from "react";
import { apiJson } from "./api";
import { getMyRoles } from "./session";
import { useUserRole } from "./UserRoleContext";
import "./cssFile/Role.css";

function Role({onTargetSet}) {
    const { userRole } = useUserRole();
    const myRoles = userRole === "candidate" ? Object.keys(getMyRoles()) : [];
    const [jobRoles, setJobRoles] = useState([]);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState("");

    useEffect(() => {
        const fetchJobRoles = async () => {
            try {
                setJobRoles((await apiJson("/job-roles")).job_roles);
            } catch (err) {
                console.error("Failed to fetch job roles:", err);
                setError("Could not load roles. Please refresh the page.");
            } finally {
                setLoading(false);
            }
        };
        fetchJobRoles();
    }, []);
    return (
        <>
            <div className="form-group">
                <label htmlFor="target-role" className="form-label">
                    Target Job Role
                </label>

                <select id="target-role" className="select-input" onChange={(e)=>onTargetSet(e.target.value)} required>
                    {loading && <option>Loading roles...</option>}

                    {error && <option disabled>{error}</option>}

                    {!loading && !error && (
                        <>
                            <option value="">Select a target role...</option>
                            {myRoles.map((name) => (
                                <option key={`mine-${name}`} value={name}>{name} (yours)</option>
                            ))}
                            {jobRoles.map((role) => (
                                <option key={role.name} value={role.name}>
                                    {role.name}
                                </option>
                            ))}
                        </>
                    )}
                </select>
            </div>
        </>
    );
}
export default Role;