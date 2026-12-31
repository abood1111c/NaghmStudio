import {createRoot} from 'react-dom/client';
import App from './App.tsx';
import Pages from './Pages.tsx';
import './index.css';

const path = window.location.pathname;
createRoot(document.getElementById('root')!).render(['/', '/guide', '/creators', '/explore', '/tools'].includes(path) ? <Pages path={path} /> : <App />);
