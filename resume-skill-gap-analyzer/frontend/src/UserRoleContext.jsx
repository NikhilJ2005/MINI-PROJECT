import { createContext, useContext, useState, useCallback, useEffect } from "react";
import { getWorkspaceToken, SIGNED_OUT_EVENT } from "./session";

const UserRoleContext = createContext(null);

function storedRole() {
  const role = localStorage.getItem("userRole");
  // The recruiter side needs a workspace, not just a saved choice.
  if (role === "recruiter" && !getWorkspaceToken()) return null;
  return role;
}

export function UserRoleProvider({ children }) {
  const [userRole, setUserRoleState] = useState(storedRole);
  const [notice, setNotice] = useState("");

  const setUserRole = useCallback((role) => {
    // Start on that side's first page, not wherever the other side was left.
    if (window.location.hash) window.location.hash = "";
    localStorage.setItem("userRole", role);
    setNotice("");
    setUserRoleState(role);
  }, []);

  // Keeps the workspace, so a recruiter can switch away and come back to it.
  const switchRole = useCallback(() => {
    localStorage.removeItem("userRole");
    setUserRoleState(null);
  }, []);

  // A workspace ends after a week, or when the visitor deletes it.
  useEffect(() => {
    const handleEnded = (e) => {
      setNotice(e.detail);
      setUserRoleState((role) => (role === "recruiter" ? null : role));
    };
    window.addEventListener(SIGNED_OUT_EVENT, handleEnded);
    return () => window.removeEventListener(SIGNED_OUT_EVENT, handleEnded);
  }, []);

  return (
    <UserRoleContext.Provider value={{ userRole, setUserRole, switchRole, notice }}>
      {children}
    </UserRoleContext.Provider>
  );
}

// eslint-disable-next-line react-refresh/only-export-components
export function useUserRole() {
  const ctx = useContext(UserRoleContext);
  if (!ctx) throw new Error("useUserRole must be used within UserRoleProvider");
  return ctx;
}
