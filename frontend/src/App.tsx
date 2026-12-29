import { BrowserRouter, NavLink, Route, Routes } from 'react-router-dom';
import { StickmanBadge } from './components/StickmanBadge';
import { HomePage } from './pages/HomePage';
import { LibraryPage } from './pages/LibraryPage';
import { JobProgressPage } from './pages/JobProgressPage';
import { WatchPage } from './pages/WatchPage';

export function App() {
  return (
    <BrowserRouter>
      <header className="topbar">
        <div className="topbar-inner">
          <NavLink to="/" className="brand">
            <StickmanBadge size={34} />
            <span>RepoSketch</span>
          </NavLink>
          <nav className="nav-links" aria-label="Primary">
            <NavLink to="/" end className={({ isActive }) => `nav-link ${isActive ? 'active' : ''}`}>
              Generate
            </NavLink>
            <NavLink to="/library" className={({ isActive }) => `nav-link ${isActive ? 'active' : ''}`}>
              Library
            </NavLink>
          </nav>
        </div>
      </header>
      <main>
        <Routes>
          <Route path="/" element={<HomePage />} />
          <Route path="/library" element={<LibraryPage />} />
          <Route path="/jobs/:jobId" element={<JobProgressPage />} />
          <Route path="/videos/:jobId" element={<WatchPage />} />
        </Routes>
      </main>
    </BrowserRouter>
  );
}
