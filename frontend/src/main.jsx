import { lazy, Suspense } from 'react';
import { createRoot } from 'react-dom/client';
import App from './App.jsx';
import './styles.css';

// Admin loads on its own so citizens never download the auth SDK.
const Admin = lazy(() => import('./Admin.jsx'));
const Track = lazy(() => import('./Track.jsx'));
const path = location.pathname;
createRoot(document.getElementById('root')).render(
  path.startsWith('/admin') ? <Suspense fallback={null}><Admin /></Suspense>
    : path.startsWith('/track') ? <Suspense fallback={null}><Track /></Suspense> : <App />,
);
