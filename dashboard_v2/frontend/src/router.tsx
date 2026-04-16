import { createBrowserRouter } from 'react-router';
import DashboardLayout from './layouts/DashboardLayout';
import OverviewPage from './pages/OverviewPage';
import WatchlistPage from './pages/WatchlistPage';
import SignalsPage from './pages/SignalsPage';
import StockDetailPage from './pages/StockDetailPage';
import PortfolioPage from './pages/PortfolioPage';
import NewsPage from './pages/NewsPage';
import DebatesPage from './pages/DebatesPage';
import DebateDetailPage from './pages/DebateDetailPage';
import LineagePage from './pages/LineagePage';
import QueuePage from './pages/QueuePage';
import TimelinePage from './pages/TimelinePage';
import HealthPage from './pages/HealthPage';
import ToolsPage from './pages/ToolsPage';

export const router = createBrowserRouter([
  {
    element: <DashboardLayout />,
    children: [
      { index: true, element: <OverviewPage /> },
      { path: 'watchlist', element: <WatchlistPage /> },
      { path: 'signals', element: <SignalsPage /> },
      { path: 'signals/:symbol', element: <SignalsPage /> },
      { path: 'stock/:symbol', element: <StockDetailPage /> },
      { path: 'portfolio', element: <PortfolioPage /> },
      { path: 'news', element: <NewsPage /> },
      { path: 'debates', element: <DebatesPage /> },
      { path: 'debates/:debateId', element: <DebateDetailPage /> },
      { path: 'lineage', element: <LineagePage /> },
      { path: 'queue', element: <QueuePage /> },
      { path: 'timeline', element: <TimelinePage /> },
      { path: 'health', element: <HealthPage /> },
      { path: 'tools', element: <ToolsPage /> },
    ],
  },
]);
