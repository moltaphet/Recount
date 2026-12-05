import { StrictMode, lazy, Suspense } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import App from './App.tsx'

// #/capture exists only in dev builds: scripts/showcase records the scene from it.
const Capture = import.meta.env.DEV ? lazy(() => import('./capture.tsx')) : null

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    {Capture && window.location.hash === '#/capture' ? <Suspense fallback={null}><Capture /></Suspense> : <App />}
  </StrictMode>,
)
