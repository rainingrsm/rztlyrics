import { ApiError } from '../../shared/api/client';
import { createRender, getJob, getProject, saveLyrics } from '../../shared/api/projects';
import type { LyricLine, Project } from '../../shared/types/project';
import { validateRenderLines } from './validation';

function createLineId(): string {
  // getRandomValues is available on HTTP origins.
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  bytes[6] = (bytes[6] & 0x0f) | 0x40; // UUID version 4
  bytes[8] = (bytes[8] & 0x3f) | 0x80; // UUID variant
  const hex = Array.from(bytes, (byte) => byte.toString(16).padStart(2, '0')).join('');
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}

/** F2: строки из вставленного текста. Пустые пропускаем, одинаковые тексты имеют разные id.
 * Перед заменой существующей разметки UI обязан запросить подтверждение потери таймингов.
 */
export function splitLyrics(text: string): LyricLine[] {
  return text.split(/\r\n?|\n/).map((line) => line.trim()).filter(Boolean).map((line) => ({
    id: createLineId(), text: line, start_ms: null, end_ms: null,
  }));
}

async function findActiveRender(projectId: string): Promise<string | undefined> {
  const { latest_job_id: latestJobId } = await getProject(projectId);
  if (!latestJobId) return undefined;

  const job = await getJob(latestJobId);
  if (job.id === latestJobId && job.project_id === projectId && (job.status === 'queued' || job.status === 'running')) {
    return job.id;
  }
}

export async function saveAndStartRender(project: Project, onSaved?: (savedProject: Project) => void): Promise<string> {
  const [issue] = validateRenderLines(project.lines, project.duration_ms);
  if (issue) throw new ApiError(422, { code: 'INVALID_TIMING', ...issue });

  const savedProject = await saveLyrics(project.id, { style: project.style, lines: project.lines });
  onSaved?.(savedProject);

  try {
    const job = await createRender(project.id);
    if (typeof job?.job_id !== 'string' || !job.job_id.trim()) {
      throw new ApiError(502, { code: 'INVALID_RENDER_RESPONSE', message: 'Сервер не вернул идентификатор задачи.' });
    }
    return job.job_id;
  } catch (error) {
    if (!(error instanceof TypeError) && !(error instanceof ApiError && error.status === 409)) throw error;

    // A conflict or lost response may leave an active job. Check it without repeating the POST.
    const activeJobId = await findActiveRender(project.id).catch(() => undefined);
    if (activeJobId) return activeJobId;
    throw error;
  }
}
