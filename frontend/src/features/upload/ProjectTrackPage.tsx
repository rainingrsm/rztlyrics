import { Link, useLoaderData } from 'react-router-dom';
import type { Project } from '../../shared/types/project';
import { AudioPlayer } from '../editor/AudioPlayer';
import { ProjectResult } from '../render/ResultPage';

export function ProjectTrackPage() {
  const project = useLoaderData<Project>();

  return (
    <section>
      <header className="page-heading heading-with-actions">
        <h1 className="editor-title">Трек</h1>
        <Link className="button" to={`/projects/${encodeURIComponent(project.id)}/edit`}>К таймингам</Link>
      </header>
      <div className="track-layout">
        {project.audio_url && (
          <section className="panel">
            <h2>Аудиодорожка</h2>
            <AudioPlayer audioUrl={project.audio_url} />
          </section>
        )}
        {project.latest_job_id && (
          <ProjectResult key={`${project.id}:${project.latest_job_id}`} projectId={project.id} initialJobId={project.latest_job_id} />
        )}
      </div>
    </section>
  );
}
