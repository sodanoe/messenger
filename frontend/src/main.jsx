import { createRoot } from 'react-dom/client';
import './index.css';
import App from './App.jsx';

import { installViewport } from './utils/viewport';

const disposeViewport = installViewport();
if (import.meta.hot) import.meta.hot.dispose(disposeViewport);

createRoot(document.getElementById('root')).render(<App />);
