import { useEffect, useState } from "react";
import { useUserRole } from "./UserRoleContext";
import "./cssFile/Header.css";

function Header() {
  const { userRole, switchRole } = useUserRole();
  const [dark, setDark] = useState(() => localStorage.getItem("theme") === "dark");

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", dark ? "dark" : "light");
    localStorage.setItem("theme", dark ? "dark" : "light");
  }, [dark]);

  useEffect(() => {
    const handleKeyDown = (e) => {
      if (e.altKey && e.key.toLowerCase() === "d") {
        e.preventDefault();
        setDark((d) => !d);
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, []);

  return (
    <header className="unified-header">
      <div className="header-brand">
        <div className="header-brand-inner">
          <div className="brand-mark">
            <span className="brand-icon">{"\u25C6"}</span>
            <span className="brand-name">SkillSync</span>
          </div>
          <div className="header-controls">
            <span className={`role-badge role-badge-${userRole}`}>Demo {userRole}</span>
            <a className="switch-role-btn" href="#/how-it-works">How it works</a>
            <button className="switch-role-btn" onClick={switchRole}>Switch</button>
            <button
              className="theme-toggle-btn"
              onClick={() => setDark((d) => !d)}
              title={dark ? "Light mode" : "Dark mode"}
              aria-label={dark ? "Use light mode" : "Use dark mode"}
            >
              {dark ? "\u2600\uFE0F" : "\uD83C\uDF19"}
            </button>
          </div>
        </div>
      </div>
    </header>
  );
}

export default Header;
