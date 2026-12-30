import type { JobProgress } from '../api/client';

function elapsed(seconds: number) {
  const whole = Math.max(0, Math.floor(seconds));
  const h = Math.floor(whole / 3600), m = Math.floor((whole % 3600) / 60), s = whole % 60;
  return h ? `${h}h ${m}m` : m ? `${m}m ${s}s` : `${s}s`;
}

export function GenerationProgress({ progress, stale = false }: { progress: JobProgress; stale?: boolean }) {
  const render = progress.status === 'running' ? progress.render_progress : null;
  const finished = progress.status === 'completed' || progress.status === 'completed_with_warnings';
  const overall = finished ? 100 : Math.min(99, Math.max(0, progress.percent_complete +
    (render ? render.percent / Math.max(1, progress.total_stages) : 0)));
  return (
    <section className="generation-progress" aria-label="Generation progress">
      <div className="progress-heading">
        <strong>{stale ? 'Last known progress' : finished ? 'Video ready' : 'Generation progress'}</strong>
        <span className="mono">{Math.round(overall)}%</span>
      </div>
      <progress className="progress-meter" aria-label="Overall stage progress" value={overall} max={100} />
      <div className="progress-caption">
        <span>{progress.completed_stages} / {progress.total_stages} stages complete</span>
        {progress.active_stage_elapsed_seconds != null && progress.status === 'running' &&
          <span>{elapsed(progress.active_stage_elapsed_seconds)} in this stage</span>}
      </div>
      {progress.current_stage === 'hyperframes_rendering' && progress.status === 'running' && (
        <div className="render-progress">
          <div className="progress-heading">
            <strong>{render?.phase || 'Preparing renderer'}</strong>
            {render && <span className="mono">{Math.round(render.percent)}%</span>}
          </div>
          <progress className="progress-meter progress-meter-render" aria-label="Renderer progress" value={render?.percent} max={100} />
          <div className="progress-caption" aria-live="polite">
            {render?.frames_done != null && render.frames_total != null && (
              <span className="mono">{render.frames_done.toLocaleString()} / {render.frames_total.toLocaleString()} frames ({Math.round(100 * render.frames_done / render.frames_total)}%)</span>
            )}
            {!stale && render?.estimated_capture_seconds_remaining != null && render.estimated_capture_seconds_remaining > 0 &&
              <span>~{elapsed(render.estimated_capture_seconds_remaining)} to finish capturing</span>}
          </div>
        </div>
      )}
    </section>
  );
}
