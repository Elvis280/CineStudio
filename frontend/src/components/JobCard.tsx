import { useState } from 'react';
import { Link } from 'react-router-dom';
import { Play } from 'lucide-react';
import { api, VideoJobSummary } from '../api/client';
import { formatDate, formatDuration } from '../utils/validation';

export function isCompleted(job: VideoJobSummary) {
  return job.status === 'completed' || job.status === 'completed_with_warnings';
}

export function JobCard({ job }: { job: VideoJobSummary }) {
  const [thumbnailFailed, setThumbnailFailed] = useState(false);
  const target = isCompleted(job) && job.has_video ? `/videos/${job.job_id}` : `/jobs/${job.job_id}`;
  const statusClass = isCompleted(job) ? 'badge-success' :
    job.status === 'failed' ? 'badge-danger' : 'badge-amber';

  return (
    <Link to={target} className="card job-card">
      <div className="thumb-wrap">
        {job.has_thumbnail && !thumbnailFailed
          ? <img src={api.thumbnailUrl(job.job_id)} alt={`${job.owner}/${job.repo} preview`} loading="lazy" onError={()=>setThumbnailFailed(true)} />
          : <div className="job-thumb-placeholder"><Play size={30} /></div>}
      </div>
      <div className="job-card-row">
        <span className="badge badge-teal mono">{job.owner}/{job.repo}</span>
        <span className={`badge ${statusClass}`}>
          {isCompleted(job) ? 'completed' : job.status}
        </span>
      </div>
      <h3>{job.title || `${job.owner}/${job.repo} Overview`}</h3>
      <div className="job-card-meta">
        <span>{formatDate(job.created_at)} · {job.narration_language === 'hinglish' ? 'Hinglish' : 'English'}</span>
        <span>{job.video_duration_seconds ? formatDuration(job.video_duration_seconds) : '-'}</span>
      </div>
    </Link>
  );
}
