import { Component, ReactNode, useEffect, useState } from "react";
import { BrowserRouter, NavLink, Route, Routes } from 'react-router-dom';
import { StickmanBadge } from './components/StickmanBadge';
import { LandingPage } from './pages/LandingPage';
import { HomePage } from './pages/HomePage';
import { LibraryPage } from './pages/LibraryPage';
import { JobProgressPage } from './pages/JobProgressPage';
import { WatchPage } from './pages/WatchPage';
import { SettingsPage } from './pages/SettingsPage';
import { requestJson } from './api/client';

class PageErrorBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  render() {
    if (this.state.failed) return <div className="container card-soft" role="alert">
      <h1>Something went wrong</h1><p>Completed videos and saved generation checkpoints are kept locally. Refresh to reconnect; after a restart, restore your API keys before resuming an interrupted job.</p>
      <button className="btn btn-primary" onClick={()=>window.location.reload()}>Reload RepoSketch</button>
      <a className="btn" href="/library">Open library</a>
    </div>;
    return this.props.children;
  }
}

export function App() {
  const [session,setSession]=useState<'checking'|'locked'|'ready'|'offline'>('checking');
  const [protectedMode,setProtectedMode]=useState(false);
  const [token,setToken]=useState('');
  const [error,setError]=useState('');
  const [busy,setBusy]=useState(false);
  async function check() {
    setError('');
    try {
      const data=await requestJson<{required:boolean;authenticated:boolean}>('/api/session');
      setProtectedMode(data.required);
      setSession(data.authenticated?'ready':'locked');
    } catch(e) { setError(e instanceof Error?e.message:'Backend unavailable');setSession('offline'); }
  }
  useEffect(()=>{ void check(); const expired=()=>setSession('locked');
    window.addEventListener('reposketch-auth-required',expired);
    return ()=>window.removeEventListener('reposketch-auth-required',expired);
  },[]);
  async function login(e:React.FormEvent<HTMLFormElement>) {
    e.preventDefault();setBusy(true);setError('');
    try{
      await requestJson('/api/session',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({token})});
      setToken('');await check();
    }catch(e){setError(e instanceof Error?e.message:'Could not sign in');}
    finally{setBusy(false);}
  }
  if(session==='checking')return <div className="container card-soft">Connecting to RepoSketch…</div>;
  if(session==='offline')return <div className="container card-soft" role="alert">
    <h1>RepoSketch is disconnected</h1><p>{error || 'Start the local backend, then try again.'}</p>
    <button className="btn btn-primary" onClick={()=>void check()}>Retry connection</button>
  </div>;
  if(session==='locked')return <div className="container"><div className="card-soft" style={{maxWidth:480,margin:'14vh auto'}}>
    <h1>RepoSketch</h1><p>Enter the local access token configured for this instance.</p>
    {error&&<div className="alert alert-error">{error}</div>}
    <form onSubmit={login}><input type="password" autoComplete="current-password" value={token} onChange={e=>setToken(e.target.value)} style={{padding:10,width:'100%'}} required/><button className="btn btn-primary" type="submit" disabled={busy} style={{marginTop:12}}>Unlock</button></form>
    <button className="btn" onClick={()=>void check()} style={{marginTop:8}}>Retry connection</button></div></div>;
  return (
    <PageErrorBoundary><BrowserRouter>
      <header className="topbar">
        <div className="topbar-inner">
          <NavLink to="/" className="brand">
            <StickmanBadge size={34} />
            <span>RepoSketch</span>
          </NavLink>
          <nav className="nav-links" aria-label="Primary">
            <NavLink to="/generate" end className={({ isActive }) => `nav-link ${isActive ? 'active' : ''}`}>
              Generate
            </NavLink>
            <NavLink to="/library" className={({ isActive }) => `nav-link ${isActive ? 'active' : ''}`}>
              Library
            </NavLink>
            <NavLink to="/settings" className={({ isActive }) => 'nav-link '+(isActive?'active':'')}>Settings</NavLink>
            {protectedMode&&<button className="btn" onClick={async()=>{try { await requestJson('/api/session',{method:'DELETE'});setSession('locked'); } catch(e) { setError(e instanceof Error?e.message:'Could not lock.');setSession('offline'); }}}>Lock</button>}
          </nav>
        </div>
      </header>
      <main>
        <Routes>
          <Route path="/" element={<LandingPage />} />
          <Route path="/generate" element={<HomePage />} />
          <Route path="/library" element={<LibraryPage />} />
          <Route path="/settings" element={<SettingsPage />} />
          <Route path="/jobs/:jobId" element={<JobProgressPage />} />
          <Route path="/videos/:jobId" element={<WatchPage />} />
          <Route path="*" element={<div className="container card-soft"><h1>Page not found</h1><p>This RepoSketch route does not exist.</p><NavLink to="/generate">Generate a video</NavLink> · <NavLink to="/library">Open library</NavLink></div>} />
        </Routes>
      </main>
    </BrowserRouter></PageErrorBoundary>
  );
}
