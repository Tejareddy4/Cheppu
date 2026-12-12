import { lazy, Suspense } from 'react';
import { createRoot } from 'react-dom/client';
import Home from './Home.jsx';
import './styles.css';

// Each page loads on its own chunk: visitors on the homepage never download the kiosk, forms or admin code.
const Kiosk = lazy(() => import('./App.jsx'));
const Forms = lazy(() => import('./Forms.jsx'));
const Admin = lazy(() => import('./Admin.jsx'));
const Track = lazy(() => import('./Track.jsx'));
const path = location.pathname;

createRoot(document.getElementById('root')).render(
  path.startsWith('/kiosk') ? <Suspense fallback={null}><Kiosk /></Suspense>
    : path.startsWith('/forms') ? <Suspense fallback={null}><Forms /></Suspense>
    : path.startsWith('/admin') ? <Suspense fallback={null}><Admin /></Suspense>
    : path.startsWith('/track') ? <Suspense fallback={null}><Track /></Suspense>
    : <Home />,
);
