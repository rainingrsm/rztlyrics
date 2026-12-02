import { useEffect, useRef, useState, type ReactNode } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { ApiError } from '../../shared/api/client';
import { getAutoTimings, getProject, saveLyrics } from '../../shared/api/projects';
import { LIMITS } from '../../shared/limits';
import type { LyricsDraft, Project } from '../../shared/types/project';
import { FieldError } from '../../shared/ui/FieldError';
import { useUnsavedChanges } from '../../shared/ui/useUnsavedChanges';
import { CABINET_PATH } from '../account/routes';
import type { ResultNavigationState } from '../render/ResultPage';
import { AudioPlayer } from './AudioPlayer';
import { saveAndStartRender, splitLyrics } from './lyrics';
import { msToSeconds } from './time';
import { TimingTable } from './TimingTable';
import { validateDraftLines, validateRenderLines, type TimingIssue } from './validation';
import { hasWordTimings } from './words';

type EditorState =
  | { status: 'loading' }
  | { status: 'error'; message: string }
  | {
    status: 'loaded';
    project: Project;
    draft: LyricsDraft;
    dirty: boolean;
    lyricsInput: string;
    appliedLyricsInput: string;
  };

type PendingOperation = 'saving' | 'starting' | 'aligning';
type OperationFeedback = { status: PendingOperation | 'saved' } | { status: 'error'; message: string };

function copyDraft(project: Project): LyricsDraft {
  return { style: project.style, lines: project.lines.map((line) => ({ ...line })) };
}

const wordFieldPath = /^lines\[(\d+)\]\.word_timings(?:\[(\d+)\](?:\.(start_ms|end_ms))?)?$/;

function validationFocusId(field: string): string | undefined {
  if (field === 'duration_ms') return 'editor-audio';
  if (field === 'lines') return 'lyrics-input';
  const word = wordFieldPath.exec(field);
  if (word) {
    const rowNumber = Number(word[1]) + 1;
    if (word[2] === undefined) return `timing-words-${rowNumber}`;
    const boundary = word[3] === 'end_ms' ? 'end' : 'start';
    return `timing-word-${boundary}-${rowNumber}-${Number(word[2]) + 1}`;
  }
  const row = /^lines\[(\d+)\](?:\.(text|id|start_ms|end_ms))?$/.exec(field);
  if (!row) return undefined;

  const index = Number(row[1]) + 1;
  if (row[2] === 'text' || row[2] === 'id') return `timing-text-${index}`;
  return row[2] === 'end_ms' ? `timing-end-${index}` : `timing-start-${index}`;
}

export function EditorPage() {
  const { id } = useParams();
  return (
    <section>
      {id ? <ProjectEditor key={id} projectId={id} /> : (
        <>
          <EditorHeading />
          <div className="panel state-panel">
            <p className="field-error" role="alert">В адресе не указан проект.</p>
            <Link className="button" to={CABINET_PATH}>В кабинет</Link>
          </div>
        </>
      )}
    </section>
  );
}

function EditorHeading({ children }: { children?: ReactNode }) {
  return (
    <header className="page-heading heading-with-actions">
      <div>
        <h1 className="editor-title">Тайминги</h1>
        <p>Укажите время всей строки или отдельных слов. Короткие фразы сформируются при создании видео.</p>
      </div>
      {children}
    </header>
  );
}

function ProjectEditor({ projectId }: { projectId: string }) {
  const navigate = useNavigate();
  const editorRef = useRef<HTMLFieldSetElement>(null);
  const activeOperation = useRef<AbortController | null>(null);
  const [state, setState] = useState<EditorState>({ status: 'loading' });
  const [lyricsError, setLyricsError] = useState<string>();
  const [currentTimeMs, setCurrentTimeMs] = useState<number | null>(null);
  const [renderIssues, setRenderIssues] = useState<TimingIssue[] | null>(null);
  const [openWordLineId, setOpenWordLineId] = useState<string>();
  const [operationFeedback, setOperationFeedback] = useState<OperationFeedback>();
  const [resultJobId, setResultJobId] = useState<string>();
  const hasUnappliedLyrics = state.status === 'loaded' && state.lyricsInput !== state.appliedLyricsInput;

  useUnsavedChanges(state.status === 'loaded' && (state.dirty || hasUnappliedLyrics));

  useEffect(() => {
    // Let the router clear the editor's blocker before opening the saved result.
    if (resultJobId) {
      const state: ResultNavigationState = { projectId, jobId: resultJobId };
      void navigate(`/projects/${encodeURIComponent(projectId)}/result`, { state });
    }
  }, [navigate, projectId, resultJobId]);

  useEffect(() => {
    const controller = new AbortController();

    void getProject(projectId, controller.signal).then((project) => {
      // Ignore a response that arrives after the editor has been closed or reset.
      if (controller.signal.aborted) return;
      const lyricsInput = project.lines.map((line) => line.text).join('\n');
      setState({
        status: 'loaded',
        project,
        draft: copyDraft(project),
        dirty: false,
        lyricsInput,
        appliedLyricsInput: lyricsInput,
      });
    }, (error: unknown) => {
      if (controller.signal.aborted) return;
      let message = 'Не удалось загрузить проект. Проверьте подключение и обновите страницу.';
      if (error instanceof ApiError) {
        message = error.status === 404 ? 'Проект не найден или недоступен.' : error.message;
      }
      setState({ status: 'error', message });
    });

    return () => controller.abort();
  }, [projectId]);

  useEffect(() => () => activeOperation.current?.abort(), []);

  useEffect(() => {
    const firstIssue = renderIssues?.[0];
    const id = firstIssue && validationFocusId(firstIssue.field);
    if (id) document.getElementById(id)?.focus();
  }, [renderIssues]);

  if (state.status !== 'loaded') {
    return (
      <>
        <EditorHeading />
        <div className="panel state-panel">
          {state.status === 'loading' ? (
            <p className="progress-label" role="status">Загружаем проект…</p>
          ) : (
            <>
              <p className="field-error" role="alert">{state.message}</p>
              <Link className="button" to={CABINET_PATH}>В кабинет</Link>
            </>
          )}
        </div>
      </>
    );
  }

  const hasDraftTimings = state.draft.lines.some(
    (line) => line.start_ms !== null || line.end_ms !== null || hasWordTimings(line.word_timings),
  );

  function getInputLines(input: string) {
    const lines = splitLyrics(input);
    if (lines.length === 0) {
      setLyricsError('Введите хотя бы одну непустую строку.');
      return;
    }
    if (lines.length > LIMITS.maxLines) {
      setLyricsError(`Введите не больше ${LIMITS.maxLines} строк.`);
      return;
    }
    const tooLongIndex = lines.findIndex((line) => [...line.text].length > LIMITS.maxTextLength);
    if (tooLongIndex !== -1) {
      setLyricsError(`Строка ${tooLongIndex + 1} должна содержать не больше ${LIMITS.maxTextLength} символов.`);
      return;
    }

    return lines;
  }

  function handleSplitLyrics() {
    if (state.status !== 'loaded' || activeOperation.current) return;
    const lines = getInputLines(state.lyricsInput);
    if (!lines || (hasDraftTimings && !window.confirm('Разбить текст заново? Текущие тайминги будут удалены.'))) return;

    setLyricsError(undefined);
    clearDraftFeedback();
    setState({ ...state, draft: { ...state.draft, lines }, dirty: true, appliedLyricsInput: state.lyricsInput });
  }

  async function handleAutoTimings() {
    if (state.status !== 'loaded' || activeOperation.current) return;
    const lines = getInputLines(state.lyricsInput);
    if (!lines) return;
    if (!state.project.audio_url) {
      setLyricsError('Загрузите аудиодорожку, чтобы расставить тайминги.');
      return;
    }
    if (hasDraftTimings && !window.confirm('Заменить текущие тайминги автоматическими?')) return;

    setLyricsError(undefined);
    const operation = beginOperation('aligning');
    try {
      const { lines: timedLines } = await getAutoTimings(state.project.id, lines, operation.signal);
      if (operation.signal.aborted) return;
      setState((current) => current === state ? {
        ...state,
        draft: { ...state.draft, lines: timedLines },
        dirty: true,
        appliedLyricsInput: state.lyricsInput,
      } : current);
    } catch (error) {
      if (operation.signal.aborted) return;
      if (error instanceof ApiError && error.details.code === 'LYRICS_AUDIO_MISMATCH') {
        setLyricsError('Текст не совпадает с аудио');
      } else {
        setLyricsError(error instanceof ApiError ? error.message : 'Не удалось расставить тайминги. Повторите попытку.');
      }
    } finally {
      activeOperation.current = null;
      if (!operation.signal.aborted) setOperationFeedback(undefined);
    }
  }

  function clearDraftFeedback() {
    setRenderIssues(null);
    setOperationFeedback(undefined);
  }

  function focusInvalidTimingInput(): boolean {
    // The last committed time can still be valid while the field contains invalid text.
    const invalidInput = editorRef.current?.querySelector<HTMLInputElement>('input:invalid');
    invalidInput?.focus();
    return Boolean(invalidInput);
  }

  function focusUnappliedLyrics(): boolean {
    if (!hasUnappliedLyrics) return false;
    setLyricsError('Нажмите «Разбить на строки», чтобы применить новый текст.');
    document.getElementById('lyrics-input')?.focus();
    return true;
  }

  function beginOperation(status: PendingOperation): AbortController {
    const controller = new AbortController();
    activeOperation.current = controller;
    setRenderIssues(null);
    setOperationFeedback({ status });
    return controller;
  }

  function acceptSavedProject(project: Project) {
    const lyricsInput = project.lines.map((line) => line.text).join('\n');
    setState((current) => current.status === 'loaded' ? {
      ...current,
      project,
      draft: copyDraft(project),
      dirty: false,
      lyricsInput,
      appliedLyricsInput: lyricsInput,
    } : current);
  }

  function getWordLineId(field: string) {
    const word = wordFieldPath.exec(field);
    if (word && state.status === 'loaded') return state.draft.lines[Number(word[1])]?.id;
  }

  function showTimingIssues(issues: TimingIssue[]) {
    const lineId = getWordLineId(issues[0].field);
    if (lineId) setOpenWordLineId(lineId);
    setRenderIssues(issues);
  }

  function showOperationError(error: unknown, fallback: string, draftSaved = false) {
    const detail = error instanceof ApiError ? error.message : fallback;
    const message = draftSaved ? `Черновик сохранён. ${detail}` : detail;
    const field = error instanceof ApiError && error.status === 422 ? error.details.field : undefined;
    const fieldId = field && validationFocusId(field);
    if (field && fieldId && (document.getElementById(fieldId) || getWordLineId(field))) {
      setOperationFeedback(undefined);
      showTimingIssues([{ field, message }]);
    } else {
      setOperationFeedback({ status: 'error', message });
    }
  }

  async function handleSave() {
    if (state.status !== 'loaded' || activeOperation.current || focusUnappliedLyrics() || focusInvalidTimingInput()) return;
    const issues = validateDraftLines(state.draft.lines, state.project.duration_ms);
    if (issues.length) {
      showTimingIssues(issues);
      return;
    }

    const operation = beginOperation('saving');
    try {
      const project = await saveLyrics(state.project.id, state.draft);
      if (operation.signal.aborted) return;
      acceptSavedProject(project);
      setOperationFeedback({ status: 'saved' });
    } catch (error) {
      if (!operation.signal.aborted) showOperationError(error, 'Не удалось сохранить черновик. Повторите попытку.');
    } finally {
      activeOperation.current = null;
    }
  }

  async function handleGenerate() {
    if (state.status !== 'loaded' || activeOperation.current || focusUnappliedLyrics() || focusInvalidTimingInput()) return;
    const issues = validateRenderLines(state.draft.lines, state.project.duration_ms);
    if (issues.length) {
      showTimingIssues(issues);
      return;
    }

    const operation = beginOperation('starting');
    let draftSaved = false;
    try {
      const jobId = await saveAndStartRender({ ...state.project, ...state.draft }, (project) => {
        draftSaved = true;
        if (!operation.signal.aborted) acceptSavedProject(project);
      });
      if (!operation.signal.aborted) setResultJobId(jobId);
    } catch (error) {
      if (!operation.signal.aborted) showOperationError(error, 'Не удалось запустить генерацию.', draftSaved);
    } finally {
      activeOperation.current = null;
    }
  }

  const audioError = renderIssues?.find(({ field }) => field === 'duration_ms')?.message;
  const lyricsMessage = lyricsError ?? renderIssues?.find(({ field }) => field === 'lines')?.message;
  const isBusy = operationFeedback?.status === 'saving' || operationFeedback?.status === 'starting' || operationFeedback?.status === 'aligning';

  return (
    <fieldset className="editor-fields" ref={editorRef} disabled={isBusy}>
      <EditorHeading>
        <div className="actions">
          <button className="button" type="button" onClick={() => void handleSave()}>Сохранить</button>
          <button className="button button-primary" type="button" onClick={() => void handleGenerate()}>Создать видео</button>
        </div>
      </EditorHeading>
      {operationFeedback?.status === 'saving' && <p className="editor-feedback progress-label" role="status">Сохраняем черновик…</p>}
      {operationFeedback?.status === 'saved' && <p className="editor-feedback" role="status">Черновик сохранён.</p>}
      {operationFeedback?.status === 'starting' && <p className="editor-feedback progress-label" role="status">Сохраняем черновик и запускаем генерацию…</p>}
      <FieldError id="editor-operation-error" message={operationFeedback?.status === 'error' ? operationFeedback.message : undefined} />
      <div className="editor-layout">
        <div className="panel audio-panel" id="editor-audio" role="group" aria-labelledby="audio-heading" tabIndex={-1}
          aria-describedby={audioError ? 'editor-audio-error' : undefined}>
          <h2 id="audio-heading">Аудиодорожка</h2>
          <AudioPlayer audioUrl={state.project.audio_url} onTimeChange={setCurrentTimeMs} />
          {(currentTimeMs !== null || state.project.duration_ms !== null) && (
            <div className="audio-time timecode">
              {currentTimeMs !== null && <span>Позиция {msToSeconds(currentTimeMs)} с</span>}
              {state.project.duration_ms !== null && <span>Длина {msToSeconds(state.project.duration_ms)} с</span>}
            </div>
          )}
          <FieldError id="editor-audio-error" message={audioError} />
        </div>
        <div className="editor-body">
          <div className="panel lyrics-panel">
            <div className="panel-heading">
              <label htmlFor="lyrics-input">Текст песни</label>
              <div className="actions">
                <button className="button" type="button" onClick={handleSplitLyrics}>Разбить на строки</button>
                <button className="button" type="button" onClick={() => void handleAutoTimings()}>Автотайминги</button>
              </div>
            </div>
            <p className="muted lyrics-help" id="lyrics-help">Вставьте текст с переносами строк. Строки целиком попадут в таблицу.</p>
            <textarea
              id="lyrics-input"
              rows={4}
              value={state.lyricsInput}
              aria-invalid={Boolean(lyricsMessage)}
              aria-describedby={lyricsMessage ? 'lyrics-help lyrics-error' : 'lyrics-help'}
              onChange={(event) => {
                setLyricsError(undefined);
                clearDraftFeedback();
                setState({ ...state, lyricsInput: event.target.value });
              }}
            />
            {operationFeedback?.status === 'aligning' && <p className="progress-label" role="status">Расставляем тайминги…</p>}
            <FieldError id="lyrics-error" message={lyricsMessage} />
          </div>
          <div className="panel timing-panel">
            <TimingTable
              lines={state.draft.lines}
              durationMs={state.project.duration_ms}
              currentTimeMs={currentTimeMs}
              issues={renderIssues ?? []}
              openWordLineId={openWordLineId}
              onOpenWordLine={setOpenWordLineId}
              onTimingInput={() => {
                clearDraftFeedback();
                if (!state.dirty) setState({ ...state, dirty: true });
              }}
              onChange={(lines) => {
                clearDraftFeedback();
                setState({ ...state, draft: { ...state.draft, lines }, dirty: true });
              }}
            />
          </div>
        </div>
      </div>
    </fieldset>
  );
}
