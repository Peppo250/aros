import { BrowserRouter as Router, Link, Navigate, Route, Routes, useParams } from 'react-router-dom';
import DashboardLayout from './layouts/DashboardLayout';
import Dashboard from './pages/Dashboard';
import NewResearch from './pages/NewResearch';
import Runs from './pages/Runs';
import RunDetails from './pages/RunDetails';
import SystemStatus from './pages/SystemStatus';
import { Card, EmptyState } from './components/ui';

// Old links (/reports/:id) open the report tab of the run page.
function ReportRedirect() {
  const { runId } = useParams();
  return <Navigate to={`/runs/${runId}?tab=report`} replace />;
}

function NotFound() {
  return (
    <Card>
      <EmptyState title="Page not found" action={<Link to="/" className="text-sm font-medium text-primary hover:underline">Go to the dashboard</Link>} />
    </Card>
  );
}

export default function App() {
  return (
    <Router>
      <DashboardLayout>
        <Routes>
          <Route path="/" element={<Dashboard />} />
          <Route path="/research/new" element={<NewResearch />} />
          <Route path="/runs" element={<Runs />} />
          <Route path="/runs/:runId" element={<RunDetails />} />
          <Route path="/reports/:runId" element={<ReportRedirect />} />
          <Route path="/projects" element={<Navigate to="/runs" replace />} />
          <Route path="/system" element={<SystemStatus />} />
          <Route path="*" element={<NotFound />} />
        </Routes>
      </DashboardLayout>
    </Router>
  );
}
