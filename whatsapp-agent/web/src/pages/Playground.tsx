import { useEffect, useState } from "react";
import { api } from "../api/client";
import { PlaygroundChat } from "../components/PlaygroundChat";

// Playground (Phase 6): the operator test-chats their org's agent in a sandbox,
// rendered as a WhatsApp conversation. Replies are grounded in the org's own KB
// and are NEVER delivered to a customer.

export function Playground() {
  const [agentName, setAgentName] = useState("Your AI Agent");
  useEffect(() => {
    api.onboardingProfile().then((p) => p.name && setAgentName(p.name)).catch(() => {});
  }, []);

  return (
    <div>
      <h1 className="page-title">Playground</h1>
      <p className="page-sub">
        Sandbox chat with your org's agent — grounded in your KB. <strong>Nothing here is sent to a customer.</strong>
      </p>
      <div style={{ maxWidth: 480 }}>
        <PlaygroundChat minHeight={460} agentName={agentName} />
      </div>
    </div>
  );
}
