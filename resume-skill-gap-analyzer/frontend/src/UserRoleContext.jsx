import { createContext, useContext, useState, useCallback, useEffect } from "react";
import { getRecruiterToken, signOutRecruiter, SIGNED_OUT_EVENT } from "./session";

const UserRoleContext = createContext(null);

function storedRole() {
  const role = localStorage.getItem("userRole");
  // Being a recruiter needs a sign-in, not just a saved choice.
  if (role === "recruiter" && !getRecruiterToken()) return null;
  return role;
}

export function UserRoleProvider({ children }) {
  const [userRole, setUserRoleState] = useState(storedRole);

  const setUserRole = useCallback((role) => {
    localStorage.setItem("userRole", role);
    setUserRoleState(role);
  }, []);

  const switchRole = useCallback(() => {
    localStorage.removeItem("userRole");
    signOutRecruiter();
    setUserRoleState(null);
  }, []);

  // The server can end a recruiter session, for example after 12 hours.
  useEffect(() => {
    const handleSignedOut = () => {
      setUserRoleState((role) => (role === "recruiter" ? null : role));
    };
    window.addEventListener(SIGNED_OUT_EVENT, handleSignedOut);
    return () => window.removeEventListener(SIGNED_OUT_EVENT, handleSignedOut);
  }, []);

  return (
    <UserRoleContext.Provider value={{ userRole, setUserRole, switchRole }}>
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
