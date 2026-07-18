import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { AppShell } from "./components/AppShell";
import { LoginPage } from "./components/LoginPage";
import { AuthProvider, useAuth } from "./auth/AuthContext";
import { WsProvider } from "./ws/WsContext";
import { Analytics } from "./pages/Analytics";
import { AIConfig } from "./pages/AIConfig";
import { Broadcasts } from "./pages/Broadcasts";
import { BuyIntent } from "./pages/BuyIntent";
import { Contacts } from "./pages/Contacts";
import { Content } from "./pages/Content";
import { Customers } from "./pages/Customers";
import { Dashboard } from "./pages/Dashboard";
import { Triggers } from "./pages/Triggers";
import { Deliverability } from "./pages/Deliverability";
import { Inbox } from "./pages/Inbox";
import { LiveSimulation } from "./pages/LiveSimulation";
import { Onboarding } from "./pages/Onboarding";
import { Pipeline } from "./pages/Pipeline";
import { Playbooks } from "./pages/Playbooks";
import { Playground } from "./pages/Playground";
import { Protection } from "./pages/Protection";
import { Sequences } from "./pages/Sequences";
import { Team } from "./pages/Team";
import { Telecaller } from "./pages/Telecaller";
import { Templates } from "./pages/Templates";
import { Tools } from "./pages/Tools";

function Gate() {
  const { operator, loading } = useAuth();
  if (loading) return <div style={{ display: "grid", placeItems: "center", height: "100vh" }}>Loading…</div>;
  if (!operator) return <LoginPage />;
  return (
    <WsProvider>
      <BrowserRouter>
        <Routes>
          <Route element={<AppShell />}>
            <Route index element={<Inbox />} />
            <Route path="dashboard" element={<Dashboard />} />
            <Route path="pipeline" element={<Pipeline />} />
            <Route path="ai-config" element={<AIConfig />} />
            <Route path="onboarding" element={<Onboarding />} />
            <Route path="playground" element={<Playground />} />
            <Route path="telecaller" element={<Telecaller />} />
            <Route path="live-simulation" element={<LiveSimulation />} />
            <Route path="contacts" element={<Contacts />} />
            <Route path="sequences" element={<Sequences />} />
            <Route path="playbooks" element={<Playbooks />} />
            <Route path="content" element={<Content />} />
            <Route path="broadcasts" element={<Broadcasts />} />
            <Route path="templates" element={<Templates />} />
            <Route path="deliverability" element={<Deliverability />} />
            <Route path="analytics" element={<Analytics />} />
            <Route path="tools" element={<Tools />} />
            <Route path="customers" element={<Customers />} />
            <Route path="triggers" element={<Triggers />} />
            <Route path="protection" element={<Protection />} />
            <Route path="buy-intent" element={<BuyIntent />} />
            <Route path="team" element={<Team />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Route>
        </Routes>
      </BrowserRouter>
    </WsProvider>
  );
}

export default function App() {
  return (
    <AuthProvider>
      <Gate />
    </AuthProvider>
  );
}
