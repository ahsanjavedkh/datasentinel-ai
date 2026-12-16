import { BrowserRouter, Route, Routes } from "react-router-dom";
import { IssueDrawer } from "./components/IssueDrawer";
import { Sidebar } from "./components/Sidebar";
import { Topbar } from "./components/Topbar";
import { AiInvestigator } from "./pages/AiInvestigator";
import { ConnectionEditor } from "./pages/ConnectionEditor";
import { Connections } from "./pages/Connections";
import { FieldMapping } from "./pages/FieldMapping";
import { IntegrityChecks } from "./pages/IntegrityChecks";
import { Overview } from "./pages/Overview";
import { Reports } from "./pages/Reports";
import { Settings } from "./pages/Settings";
import { TestRuns } from "./pages/TestRuns";
import { DashboardProvider } from "./state";

export function Layout() {
  return (
    <DashboardProvider>
      <div className="app">
        <Sidebar />
        <div className="main">
          <Topbar />
          <main>
            <Routes>
              <Route path="/" element={<Overview />} />
              <Route path="/connections" element={<Connections />} />
              <Route path="/connections/new" element={<ConnectionEditor />} />
              <Route path="/connections/:id" element={<ConnectionEditor key="edit" />} />
              <Route path="/mapping" element={<FieldMapping />} />
              <Route path="/checks" element={<IntegrityChecks />} />
              <Route path="/investigator" element={<AiInvestigator />} />
              <Route path="/runs" element={<TestRuns />} />
              <Route path="/reports" element={<Reports />} />
              <Route path="/settings" element={<Settings />} />
              <Route path="*" element={<Overview />} />
            </Routes>
          </main>
        </div>
        <IssueDrawer />
      </div>
    </DashboardProvider>
  );
}

export default function App() {
  return (
    <BrowserRouter>
      <Layout />
    </BrowserRouter>
  );
}
