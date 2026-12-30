import { ArrowDown, ArrowRight, AudioLines, Braces, Cable, CheckCircle2, Clapperboard, GitBranch, Github, KeyRound, Play, Sparkles } from 'lucide-react';
import { Link } from 'react-router-dom';
import { StickmanBadge } from '../components/StickmanBadge';

const steps = [
  { number: '01', icon: Github, title: 'Paste a GitHub URL', text: 'RepoSketch reads the public repository and identifies its core technologies.' },
  { number: '02', icon: GitBranch, title: 'Review the architecture', text: 'Retrieve the GitDiagram map and preview the components before generating.' },
  { number: '03', icon: Clapperboard, title: 'Watch the explanation', text: 'AI-written narration, animated diagrams and our stickman teacher turn the code into a video.' },
];

function ExplainerIllustration() {
  return (
    <div className="landing-visual" aria-label="Illustration of a repository becoming an animated explainer">
      <div className="landing-repo-strip">
        <span className="landing-repo-icon"><Github size={20} /></span>
        <span><small>SOURCE REPOSITORY</small><strong>karpathy / micrograd</strong></span>
        <span className="landing-ready"><CheckCircle2 size={15} /> Indexed</span>
      </div>
      <div className="landing-visual-connector"><ArrowDown size={20} /></div>
      <div className="landing-player">
        <div className="landing-player-top">
          <span><span className="landing-live-dot" /> Architecture walkthrough</span>
          <span>ILLUSTRATION</span>
        </div>
        <svg className="landing-diagram" viewBox="0 0 560 310" role="img" aria-label="An animated presenter pointing toward a simple architecture map">
          <defs>
            <marker id="landing-arrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
              <path d="M0 0 L10 5 L0 10z" fill="#1a535c" />
            </marker>
            <pattern id="landing-dots" width="19" height="19" patternUnits="userSpaceOnUse">
              <circle cx="2" cy="2" r="1" fill="#d5cfc0" opacity=".6" />
            </pattern>
          </defs>
          <rect width="560" height="310" rx="10" fill="#fffdf5"/>
          <rect width="560" height="310" rx="10" fill="url(#landing-dots)"/>
          <text x="26" y="36" fill="#525860" fontSize="12" fontWeight="700" letterSpacing="2">HOW IT WORKS</text>
          <path d="M276 100 C276 125 244 123 244 151" fill="none" stroke="#1a535c" strokeWidth="3" markerEnd="url(#landing-arrow)" />
          <path d="M384 100 C384 125 434 123 434 151" fill="none" stroke="#1a535c" strokeWidth="3" markerEnd="url(#landing-arrow)" />
          <path d="M306 181 C350 181 346 181 372 181" fill="none" stroke="#1a535c" strokeWidth="3" markerEnd="url(#landing-arrow)" />
          <path d="M434 211 C434 243 350 240 350 265" fill="none" stroke="#1a535c" strokeWidth="3" markerEnd="url(#landing-arrow)" />
          <g transform="translate(248 54)">
            <rect width="164" height="46" rx="12" fill="#e3f1f2" stroke="#1a535c" strokeWidth="2.5"/>
            <text x="82" y="28" textAnchor="middle" fill="#1a535c" fontSize="15" fontWeight="700">Input values</text>
          </g>
          <g transform="translate(184 151)">
            <rect width="122" height="60" rx="12" fill="#fef3c7" stroke="#a45b08" strokeWidth="3"/>
            <text x="61" y="26" textAnchor="middle" fill="#92400e" fontSize="14" fontWeight="800">Value engine</text>
            <text x="61" y="43" textAnchor="middle" fill="#92400e" fontSize="11">engine.py</text>
          </g>
          <g transform="translate(373 151)">
            <rect width="124" height="60" rx="12" fill="#e3f1f2" stroke="#1a535c" strokeWidth="2"/>
            <text x="62" y="27" textAnchor="middle" fill="#1a535c" fontSize="14" fontWeight="700">Backprop</text>
            <text x="62" y="43" textAnchor="middle" fill="#1a535c" fontSize="11">Gradients</text>
          </g>
          <g transform="translate(276 260)">
            <rect width="148" height="34" rx="10" fill="#fffdf5" stroke="#1e2022" strokeWidth="2"/>
            <text x="74" y="22" textAnchor="middle" fill="#1e2022" fontSize="13" fontWeight="700">Training update</text>
          </g>
          <g transform="translate(16 126)" stroke="#1e2022" strokeWidth="4" strokeLinecap="round" strokeLinejoin="round">
            <circle cx="76" cy="46" r="34" fill="#fffdf5"/>
            <path d="M43 39 Q42 12 68 13 Q96 6 110 31 Q91 25 78 31 Q62 27 43 39Z" fill="#1a535c"/>
            <ellipse cx="66" cy="47" rx="2.2" ry="4" fill="#1e2022" stroke="none"/>
            <ellipse cx="89" cy="47" rx="2.2" ry="4" fill="#1e2022" stroke="none"/>
            <path d="M68 62 Q78 70 88 60" fill="none" strokeWidth="3"/>
            <path d="M76 82 L76 122 M76 92 L45 109 M76 92 L110 78 L148 56 M76 122 L57 155 M76 122 L96 155" fill="none"/>
            <circle cx="150" cy="55" r="5" fill="#fffdf5"/>
            <path d="M155 52 L187 42" stroke="#f59e0b" strokeWidth="3" strokeDasharray="4 6" />
          </g>
          <text x="96" y="68" fill="#1a535c" fontSize="12" fontWeight="700" transform="rotate(-5 96 68)">follow the flow!</text>
          <path d="M94 75 Q128 71 149 84" fill="none" stroke="#f59e0b" strokeWidth="2.5" strokeLinecap="round"/>
        </svg>
        <div className="landing-captions"><AudioLines size={16} /><span>“Let's follow how values move through the engine.”</span></div>
        <div className="landing-player-controls" aria-hidden="true">
          <span className="landing-play"><Play size={15} fill="currentColor" /></span>
          <span className="landing-track"><span /></span>
          <span className="mono">1080p</span>
        </div>
      </div>
      <div className="landing-visual-tags">
        <span><Braces size={14} /> Source evidence</span>
        <span><AudioLines size={14} /> English / Hinglish</span>
        <span><Sparkles size={14} /> Animated SVG</span>
      </div>
    </div>
  );
}

export function LandingPage() {
  return (
    <div className="landing container">
      <section className="landing-hero">
        <div className="landing-copy">
          <span className="landing-eyebrow"><span className="landing-live-dot" /> FROM CODE TO CLARITY</span>
          <h1>Understand any repo.<br /><span>See it in motion.</span></h1>
          <p>Turn a public GitHub repository into a visual explanation of its purpose, architecture and technology stack. No more digging through files to figure out where to start.</p>
          <div className="landing-actions">
            <Link className="btn btn-primary landing-cta" to="/generate?setup=keys">Get Started <ArrowRight size={20} /></Link>
            <a className="landing-secondary" href="#how-it-works">How it works <ArrowDown size={16} /></a>
          </div>
          <div className="landing-note"><KeyRound size={14} /> Bring your own free API keys <span>·</span> No paid model fallback</div>
        </div>
        <ExplainerIllustration />
      </section>
      <section className="landing-how" id="how-it-works">
        <div className="landing-section-title">
          <span className="landing-eyebrow">THE WORKFLOW</span>
          <h2>From repository to video in three steps.</h2>
        </div>
        <div className="landing-steps">
          {steps.map(({number, icon: Icon, title, text}) => (
            <article className="landing-step" key={number}>
              <div className="landing-step-top"><span className="landing-step-icon"><Icon size={24}/></span><span className="mono">{number}</span></div>
              <h3>{title}</h3><p>{text}</p>
            </article>
          ))}
        </div>
      </section>
      <section className="landing-bottom">
        <StickmanBadge size={56} />
        <div>
          <h2>Ready to explain your first repository?</h2>
          <p>Use Groq and Gemini free-tier accounts, review the map, and choose your narration voice.</p>
        </div>
        <Link to="/generate?setup=keys" className="btn">Start exploring <ArrowRight size={17}/></Link>
      </section>
      <footer className="landing-footer"><span>RepoSketch · An AI-powered learning project</span><span><Cable size={14}/> Groq, Gemini, GitDiagram & HyperFrames</span></footer>
    </div>
  );
}
