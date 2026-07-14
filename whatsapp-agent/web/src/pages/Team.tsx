import { useCallback, useEffect, useState } from "react";
import { api, ApiError } from "../api/client";
import type { InviteMemberBody, Role, TeamMemberAccount } from "../api/types";

// Team management (Phase 6): invite reps, set role / availability / working hours /
// timezone / open-lead capacity. Capacity + timezone feed lead rotation. All
// mutations are admin-only server-side; agents see a read-only roster.

const ROLE_OPTIONS: Role[] = ["admin", "agent"];
const EMPTY_INVITE: InviteMemberBody = {
  username: "",
  name: "",
  password: "",
  role: "agent",
  timezone: "Asia/Kolkata",
  max_open_leads: 0,
};

export function Team() {
  const [members, setMembers] = useState<TeamMemberAccount[]>([]);
  const [invite, setInvite] = useState<InviteMemberBody>(EMPTY_INVITE);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(
    () => api.teamMembers().then(setMembers).catch((e) => setError(e instanceof ApiError ? e.message : "Load failed")),
    [],
  );
  useEffect(() => {
    load();
  }, [load]);

  // Wrap a mutation: surface errors, refresh the roster on success.
  const run = async (fn: () => Promise<unknown>) => {
    setError(null);
    setBusy(true);
    try {
      await fn();
      await load();
      return true;
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Action failed");
      return false;
    } finally {
      setBusy(false);
    }
  };

  const submitInvite = async () => {
    if (!invite.username.trim() || !invite.name.trim() || !invite.password) return;
    const ok = await run(() => api.inviteMember(invite));
    if (ok) setInvite(EMPTY_INVITE);
  };

  const capacityLabel = (n: number) => (n > 0 ? `${n} open` : "unlimited");

  return (
    <div>
      <h1 className="page-title">Team</h1>
      <p className="page-sub">
        Invite reps, set roles &amp; availability. Capacity and timezone drive lead rotation.
      </p>

      {error && <div className="error" style={{ marginBottom: 14 }}>{error}</div>}

      <div className="card" style={{ marginBottom: 18 }}>
        <strong>Invite a team member</strong>
        <div className="form-grid" style={{ marginTop: 10, maxWidth: "none", gridTemplateColumns: "repeat(auto-fill, minmax(170px, 1fr))" }}>
          <input placeholder="Name" value={invite.name} onChange={(e) => setInvite({ ...invite, name: e.target.value })} />
          <input placeholder="Username (login)" value={invite.username} onChange={(e) => setInvite({ ...invite, username: e.target.value })} />
          <input type="password" placeholder="Temp password" value={invite.password} onChange={(e) => setInvite({ ...invite, password: e.target.value })} />
          <select value={invite.role} onChange={(e) => setInvite({ ...invite, role: e.target.value as Role })}>
            {ROLE_OPTIONS.map((r) => <option key={r} value={r}>{r}</option>)}
          </select>
          <input placeholder="Timezone (IANA)" value={invite.timezone ?? ""} onChange={(e) => setInvite({ ...invite, timezone: e.target.value })} />
          <input
            type="number"
            min="0"
            placeholder="Capacity (0=∞)"
            value={invite.max_open_leads ?? 0}
            onChange={(e) => setInvite({ ...invite, max_open_leads: Number(e.target.value) })}
          />
          <button className="btn-sm purple" disabled={busy || !invite.username.trim() || !invite.name.trim() || !invite.password} onClick={submitInvite}>
            Invite
          </button>
        </div>
      </div>

      <table className="grid">
        <thead>
          <tr>
            <th>Name</th>
            <th>Username</th>
            <th>Role</th>
            <th>Timezone</th>
            <th>Capacity</th>
            <th>Available</th>
            <th>Active</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          {members.map((m) => {
            const isOwner = m.role === "owner";
            return (
              <tr key={m.id}>
                <td>{m.name}</td>
                <td className="muted">{m.username}</td>
                <td>
                  {isOwner ? (
                    <span className="chip">owner</span>
                  ) : (
                    <select
                      value={m.role}
                      disabled={busy}
                      onChange={(e) => run(() => api.updateMember(m.id, { role: e.target.value as Role }))}
                    >
                      {ROLE_OPTIONS.map((r) => <option key={r} value={r}>{r}</option>)}
                    </select>
                  )}
                </td>
                <td className="muted">{m.timezone ?? "UTC"}</td>
                <td>
                  {isOwner ? (
                    "—"
                  ) : (
                    <input
                      type="number"
                      min="0"
                      style={{ width: 70 }}
                      defaultValue={m.max_open_leads}
                      disabled={busy}
                      title={capacityLabel(m.max_open_leads)}
                      onBlur={(e) => {
                        const v = Number(e.target.value);
                        if (v !== m.max_open_leads) run(() => api.updateMember(m.id, { max_open_leads: v }));
                      }}
                    />
                  )}
                </td>
                <td>
                  <button
                    className={`btn-sm ${m.is_available ? "green" : ""}`}
                    disabled={busy || isOwner}
                    onClick={() => run(() => api.updateMember(m.id, { is_available: !m.is_available }))}
                  >
                    {m.is_available ? "available" : "away"}
                  </button>
                </td>
                <td>
                  <span className={`st ${m.is_active ? "green" : "grey"}`}>{m.is_active ? "active" : "disabled"}</span>
                </td>
                <td>
                  {!isOwner && (
                    <button className="btn-sm danger" disabled={busy} onClick={() => run(() => api.deleteMember(m.id))}>
                      Remove
                    </button>
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
