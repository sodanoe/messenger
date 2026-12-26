import { createRoot } from 'react-dom/client';
import './index.css';
import App from './App.jsx';

import { installViewport } from './utils/viewport';
import { installAppearance } from './utils/appearance';

const disposeViewport = installViewport();
const disposeAppearance = installAppearance();
if (import.meta.hot) import.meta.hot.dispose(() => {disposeViewport();disposeAppearance();});

createRoot(document.getElementById('root')).render(<App />);
