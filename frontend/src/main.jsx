import { lazy, Suspense } from 'react';
import { createRoot } from 'react-dom/client';

// Three separate places, each on its own chunk with its own styles; router.js moves between pages inside one of them.
const Kiosk = lazy(() => import('./App.jsx'));
const Admin = lazy(() => import('./Admin.jsx'));
const Site = lazy(() => import('./Site.jsx'));
const App = /^\/kiosk(\/|$)/.test(location.pathname) ? Kiosk : /^\/admin(\/|$)/.test(location.pathname) ? Admin : Site;

createRoot(document.getElementById('root')).render(<Suspense fallback={null}><App /></Suspense>);
