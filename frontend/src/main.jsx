import { createRoot } from 'react-dom/client';
import App from './App.jsx';
import './styles.css';
import './review-fixes.css'; // must load after styles.css so the review fixes win

createRoot(document.getElementById('root')).render(<App />);
