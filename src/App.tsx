import React, { lazy, Suspense, useState } from 'react';
import { Header } from './components/Header';
import { Sidebar, type PageViewId } from './components/Sidebar';

const DashboardView = lazy(async () => ({ default: (await import('./views/DashboardView')).DashboardView }));
const WaterLevelView = lazy(async () => ({ default: (await import('./views/WaterLevelView')).WaterLevelView }));
const RiverNetworkView = lazy(async () => ({ default: (await import('./views/RiverNetworkView')).RiverNetworkView }));
const ForecastView = lazy(async () => ({ default: (await import('./views/ForecastView')).ForecastView }));
const JourneyAnalysisView = lazy(async () => ({ default: (await import('./views/JourneyAnalysisView')).JourneyAnalysisView }));
const DepartureRecommendView = lazy(async () => ({ default: (await import('./views/DepartureRecommendView')).DepartureRecommendView }));
const AIModelView = lazy(async () => ({ default: (await import('./views/AIModelView')).AIModelView }));
const SettingsView = lazy(async () => ({ default: (await import('./views/SettingsView')).SettingsView }));
const JourneySimulationView = lazy(async () => ({ default: (await import('./views/JourneySimulationView')).JourneySimulationView }));

export const App: React.FC = () => {
  const [activePage, setActivePage] = useState<PageViewId>('dashboard');

  const renderActiveView = () => {
    switch (activePage) {
      case 'dashboard':
        return <DashboardView />;
      case 'waterlevel':
        return <WaterLevelView />;
      case 'rivernetwork':
        return <RiverNetworkView />;
      case 'forecast':
        return <ForecastView />;
      case 'journey':
        return <JourneyAnalysisView />;
      case 'recommendation':
        return <DepartureRecommendView />;
      case 'aimodel':
        return <AIModelView />;
      case 'settings':
        return <SettingsView />;
      case 'simulation':
        return <JourneySimulationView />;
      default:
        return <DashboardView />;
    }
  };

  return (
    <div className="app-container">
      <Sidebar activePage={activePage} onSelectPage={(pageId) => setActivePage(pageId)} />
      <div className="main-content">
        <Header />
        <Suspense fallback={<div className="page-container"><div className="card">Đang tải màn hình…</div></div>}>
          {renderActiveView()}
        </Suspense>
      </div>
    </div>
  );
};

export default App;
