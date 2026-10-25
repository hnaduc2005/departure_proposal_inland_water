import React, { lazy, Suspense, useEffect, useState } from 'react';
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
  const [navigationOpen, setNavigationOpen] = useState(false);
  const selectPage = (pageId: PageViewId) => {
    setActivePage(pageId);
    setNavigationOpen(false);
  };
  useEffect(() => {
    const desktop = window.matchMedia('(min-width: 768px)');
    const closeOnDesktop = () => { if (desktop.matches) setNavigationOpen(false); };
    desktop.addEventListener('change', closeOnDesktop);
    return () => desktop.removeEventListener('change', closeOnDesktop);
  }, []);
  useEffect(() => {
    if (!navigationOpen) return;
    const previousFocus = document.activeElement;
    const buttons = Array.from(document.querySelectorAll<HTMLButtonElement>('#app-sidebar button'));
    buttons[0]?.focus();
    const handleKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setNavigationOpen(false);
      if (event.key !== 'Tab' || !buttons.length) return;
      const first = buttons[0], last = buttons[buttons.length - 1];
      if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
      else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
    };
    document.addEventListener('keydown', handleKey);
    return () => {
      document.removeEventListener('keydown', handleKey);
      if (previousFocus instanceof HTMLElement) previousFocus.focus();
    };
  }, [navigationOpen]);
  useEffect(() => {
    const showSimulation = () => { setActivePage('simulation'); setNavigationOpen(false); };
    window.addEventListener('open-journey-simulation', showSimulation);
    return () => window.removeEventListener('open-journey-simulation', showSimulation);
  }, []);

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
      <Sidebar activePage={activePage} onSelectPage={selectPage} open={navigationOpen} onClose={() => setNavigationOpen(false)} />
      <div className="main-content" inert={navigationOpen}>
        <Header navigationOpen={navigationOpen} onToggleNavigation={() => setNavigationOpen((open) => !open)} />
        <Suspense fallback={<div className="page-container"><div className="card">Đang tải màn hình…</div></div>}>
          {renderActiveView()}
        </Suspense>
      </div>
    </div>
  );
};

export default App;
