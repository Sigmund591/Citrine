import React from 'react'
import ReactDOM from 'react-dom/client'
import App from './App'
import './theme.generated.css'
import './tokens.css'
import './index.css'
import { applyTheme, getStoredTheme } from './themes'

// index.html applies the stored theme before first paint; this validates it and persists the result
applyTheme(getStoredTheme())

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
)

