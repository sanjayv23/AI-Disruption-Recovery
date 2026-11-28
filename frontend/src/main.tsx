import { Component, StrictMode, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Route, Routes } from "react-router-dom";
import "./styles.css";
import Layout from "./components/Layout";
import { ToastProvider } from "./components/ui";
import { LiveProvider } from "./hooks/live";
import CommandCenter from "./pages/CommandCenter";
import { DisruptionDetail, DisruptionList } from "./pages/Disruptions";
import Recovery from "./pages/Recovery";
import NetworkPage from "./pages/NetworkPage";
import Infrastructure from "./pages/Infrastructure";
import Communications from "./pages/Communications";
import Passenger from "./pages/Passenger";
import Agents from "./pages/Agents";
import Audit from "./pages/Audit";
import Simulator from "./pages/Simulator";

class Boundary extends Component<{ children: ReactNode }, { err: Error | null }> {
  state = { err: null as Error | null };
  static getDerivedStateFromError(err: Error) { return { err }; }
  render() {
    if (this.state.err) {
      return (
        <div style={{ padding: 40 }}>
          <div className="banner danger" role="alert">Something went wrong rendering this view: {this.state.err.message}
            <button className="btn sm" onClick={() => { this.setState({ err: null }); }}>Try again</button>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <Boundary>
      <BrowserRouter>
        <ToastProvider>
          <LiveProvider>
            <Routes>
              <Route element={<Layout />}>
                <Route index element={<CommandCenter />} />
                <Route path="disruptions" element={<DisruptionList />} />
                <Route path="disruptions/:id" element={<DisruptionDetail />} />
                <Route path="recovery" element={<Recovery />} />
                <Route path="recovery/:did" element={<Recovery />} />
                <Route path="network" element={<NetworkPage />} />
                <Route path="infrastructure" element={<Infrastructure />} />
                <Route path="communications" element={<Communications />} />
                <Route path="passenger" element={<Passenger />} />
                <Route path="agents" element={<Agents />} />
                <Route path="audit" element={<Audit />} />
                <Route path="simulator" element={<Simulator />} />
                <Route path="*" element={<div className="page"><h1>Page not found</h1></div>} />
              </Route>
            </Routes>
          </LiveProvider>
        </ToastProvider>
      </BrowserRouter>
    </Boundary>
  </StrictMode>,
);
