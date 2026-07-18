import { useEffect, useState } from "react";
import { NavLink, Outlet } from "react-router-dom";
import { useAuth } from "../auth/AuthContext";
import { useWs } from "../ws/WsContext";

const NAV = [
  { to: "/", label: "Inbox", end: true },
  { to: "/dashboard", label: "Dashboard" },
  { to: "/pipeline", label: "Pipeline" },
  { to: "/customers", label: "Customers" },
  { to: "/ai-config", label: "AI Config", adminOnly: true },
  { to: "/onboarding", label: "Onboarding" },
  { to: "/playground", label: "Playground" },
  { to: "/telecaller", label: "AI Telecaller" },
  { to: "/live-simulation", label: "Live Simulation" },
  { to: "/triggers", label: "Triggers" },
  { to: "/protection", label: "Protection" },
  { to: "/sequences", label: "Sequences" },
  { to: "/playbooks", label: "Playbooks" },
  { to: "/content", label: "Content" },
  { to: "/broadcasts", label: "Broadcasts" },
  { to: "/templates", label: "Templates" },
  { to: "/deliverability", label: "Deliverability" },
  { to: "/analytics", label: "Analytics" },
  { to: "/tools", label: "Tools" },
  { to: "/buy-intent", label: "Buy intent", adminOnly: true },
  { to: "/team", label: "Team", adminOnly: true },
];

export function AppShell() {
  const { operator, logout } = useAuth();
  const { live, lastType: lastEvent } = useWs();
  // Team management is admin-only; hide it from agents (server also enforces RBAC).
  const isAdmin = operator?.role === "owner" || operator?.role === "admin";
  const nav = NAV.filter((item) => !item.adminOnly || isAdmin);

  // Opt-in dark theme, persisted; default stays light so nothing changes unexpectedly.
  const [dark, setDark] = useState(() => localStorage.getItem("theme") === "dark");
  useEffect(() => {
    document.body.classList.toggle("dark", dark);
    localStorage.setItem("theme", dark ? "dark" : "light");
  }, [dark]);

  return (
    <div className="shell">
      <aside className="sidebar">
        <div className="brand">
          artintele<span className="dot">.</span>
        </div>
        <nav className="nav">
          {nav.map((item) => (
            <NavLink key={item.to} to={item.to} end={item.end} className={({ isActive }) => (isActive ? "active" : "")}>
              {item.label}
            </NavLink>
          ))}
        </nav>
        <div className="sidebar-foot">Operator Console · v0.2.0</div>
      </aside>

      <div className="main">
        <header className="topbar">
          <span className="live">
            <span className={`pip ${live ? "on" : ""}`} />
            {live ? "Live" : "Offline"}
            {lastEvent && <em>&nbsp;· {lastEvent}</em>}
          </span>
          <div className="who">
            <button className="btn-ghost" title="Toggle theme" onClick={() => setDark((d) => !d)}>
              {dark ? "☀ Light" : "☾ Dark"}
            </button>
            <span>{operator?.username}</span>
            <button className="btn-ghost" onClick={() => void logout()}>
              Sign out
            </button>
          </div>
        </header>
        <main className="content">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
