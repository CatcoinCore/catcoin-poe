import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import App from './App';
import './styles.css';

// A new ticket link opened in a tab that already shows the quiz only changes
// the fragment, which does not reload the page. Reload so the ticket is used.
window.addEventListener('hashchange', () => {
  if (new URLSearchParams(window.location.hash.replace(/^#/, '')).has('t')) {
    window.location.reload();
  }
});

document.title = (import.meta.env.VITE_QUIZ_TITLE ?? '').trim() || 'Quiz';

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
