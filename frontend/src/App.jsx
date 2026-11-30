import React from 'react';
import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom';
import { SwarmProvider } from './context/SwarmContext';
import { MainLayout } from './layouts/MainLayout';
import { LandingPage } from './pages/LandingPage';
import { LiveSimulationPage } from './pages/LiveSimulationPage';
import { EdgeAILabPage } from './pages/EdgeAILabPage';
import { CoordinationPage } from './pages/CoordinationPage';
import { AnalyticsPage } from './pages/AnalyticsPage';
import { AboutPage } from './pages/AboutPage';

export default function App() {
  return (
    <SwarmProvider>
      <BrowserRouter>
        <Routes>
          <Route path="/" element={<LandingPage />} />
          <Route element={<MainLayout />}>
            <Route path="/simulation" element={<LiveSimulationPage />} />
            <Route path="/edge-lab" element={<EdgeAILabPage />} />
            <Route path="/coordination" element={<CoordinationPage />} />
            <Route path="/analytics" element={<AnalyticsPage />} />
            <Route path="/about" element={<AboutPage />} />
            <Route path="/fleet" element={<Navigate to="/edge-lab" replace />} />
            <Route path="/faults" element={<Navigate to="/edge-lab" replace />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Route>
        </Routes>
      </BrowserRouter>
    </SwarmProvider>
  );
}
