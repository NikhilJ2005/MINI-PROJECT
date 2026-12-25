import { useEffect, useState } from "react";
import { apiJson } from "./api";
import { saveRecruiterToken } from "./session";
import { useUserRole } from "./UserRoleContext";

function RecruiterLogin({ onBack }) {
  const { setUserRole } = useUserRole();
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [enabled, setEnabled] = useState(true);

  useEffect(() => {
    apiJson("/config")
      .then((config) => setEnabled(config.recruiter_login_enabled))
      .catch((err) => setError(err.message));
  }, []);

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError("");
    setLoading(true);
    try {
      const { token } = await apiJson("/login", { json: { password } });
      saveRecruiterToken(token);
      setUserRole("recruiter");
    } catch (err) {
      setError(err.message);
      setLoading(false);
    }
  };

  return (
    <form className="recruiter-login" onSubmit={handleSubmit}>
      <h2 className="role-card-title">Recruiter sign-in</h2>
      {enabled ? (
        <>
          <label htmlFor="recruiter-password">Password</label>
          <input
            id="recruiter-password"
            type="password"
            className="text-input"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            autoComplete="current-password"
            autoFocus
            required
          />
        </>
      ) : (
        <p>
          Recruiter access is not set up yet. The site owner needs to add a
          RECRUITER_PASSWORD setting to the server.
        </p>
      )}
      {error && <div className="error-message" role="alert">{error}</div>}
      <div className="recruiter-login-actions">
        <button type="button" className="recruiter-login-back" onClick={onBack}>Back</button>
        {enabled && (
          <button type="submit" className="submit-btn" disabled={loading}>
            {loading ? "Signing in..." : "Sign in"}
          </button>
        )}
      </div>
    </form>
  );
}

export default RecruiterLogin;
