import React, { lazy, Suspense, useEffect, useState } from 'react';
import { Header } from './components/Header';
import { Sidebar, type PageViewId } from './components/Sidebar';
import { ViewBoundary } from './components/ViewBoundary';
import type { DepartureScenario } from './hooks/useSimulatedDepartures';
import type { DecisionRun } from './services/api';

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
  const [departureScenario, setDepartureScenario] = useState<DepartureScenario | null>(null);
  const [simulationScenario, setSimulationScenario] = useState<DepartureScenario | null>(null);
  const [recommendationVisited, setRecommendationVisited] = useState(false);
  const [modelRevision, setModelRevision] = useState(0);
  const [lastComparison, setLastComparison] = useState<DecisionRun | null>(null);
  const selectPage = (pageId: PageViewId) => {
    if (pageId === 'recommendation') setRecommendationVisited(true);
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
  useEffect(() => {
    const modelChanged = (event: Event) => {
      if (event instanceof CustomEvent && event.detail?.scope === 'monitoring') return;
      setDepartureScenario(null);
      setSimulationScenario(null);
      setLastComparison(null);
      setModelRevision(n => n + 1);
    };
    window.addEventListener('forecast-model-changed', modelChanged);
    return () => window.removeEventListener('forecast-model-changed', modelChanged);
  }, []);

  const renderActiveView = () => {
    switch (activePage) {
      case 'dashboard':
        return <DashboardView lastComparison={lastComparison} onCompare={() => selectPage('recommendation')} />;
      case 'waterlevel':
        return <WaterLevelView />;
      case 'rivernetwork':
        return <RiverNetworkView />;
      case 'forecast':
        return <ForecastView />;
      case 'journey':
        return <JourneyAnalysisView />;
      case 'recommendation':
        return null;
      case 'aimodel':
        return <AIModelView />;
      case 'settings':
        return <SettingsView />;
      case 'simulation':
        return <JourneySimulationView initialScenario={simulationScenario} onScenario={setSimulationScenario} onCompared={setLastComparison}
          onBack={() => selectPage('recommendation')} onCompare={(scenario) => {
            setDepartureScenario({ ...scenario });
            selectPage('recommendation');
          }} />;
      default:
        return <DashboardView lastComparison={lastComparison} onCompare={() => selectPage('recommendation')} />;
    }
  };

  return (
    <div className="app-container">
      <Sidebar activePage={activePage} onSelectPage={selectPage} open={navigationOpen} onClose={() => setNavigationOpen(false)} />
      <div className="main-content" inert={navigationOpen}>
        <Header navigationOpen={navigationOpen} onToggleNavigation={() => setNavigationOpen((open) => !open)} />
        {/* Keep the lightweight recommendation form and its in-flight comparison
            alive while the simulator is open, including navigation via Sidebar. */}
        {recommendationVisited && <div className="page-host" hidden={activePage !== 'recommendation'}>
          <ViewBoundary key={modelRevision}><Suspense fallback={<div className="page-container"><div className="card">Đang tải đề xuất…</div></div>}>
            <DepartureRecommendView scenario={departureScenario} onCompared={setLastComparison} />
          </Suspense></ViewBoundary>
        </div>}
        <ViewBoundary key={activePage}><Suspense fallback={<div className="page-container"><div className="card">Đang tải màn hình…</div></div>}>
          {renderActiveView()}
        </Suspense></ViewBoundary>
      </div>
    </div>
  );
};

export default App;
