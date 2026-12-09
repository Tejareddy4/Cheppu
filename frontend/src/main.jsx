import { lazy, Suspense } from 'react';
import { createRoot } from 'react-dom/client';
import App from './App.jsx';
import './styles.css';
import './review-fixes.css'; // must load after styles.css so the review fixes win

// Admin loads on its own so citizens never download the auth SDK.
const Admin = lazy(() => import('./Admin.jsx'));
createRoot(document.getElementById('root')).render(
  location.pathname.startsWith('/admin') ? <Suspense fallback={null}><Admin /></Suspense> : <App />,
);
