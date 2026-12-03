import { useCallback, useEffect, useRef, useState } from 'react';
import type { CSSProperties } from 'react';
import './videoResult.css';

function formatTime(seconds: number) {
  const total = Math.floor(seconds);
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, '0')}`;
}

export function VideoResult({
  videoUrl, poster, trackName, clipTime, showDownloads = true, mp4DownloadUrl, assDownloadUrl,
}: {
  videoUrl: string;
  poster?: string;
  trackName?: string;
  clipTime?: string;
  showDownloads?: boolean;
  mp4DownloadUrl?: string;
  assDownloadUrl?: string;
}) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const stageRef = useRef<HTMLDivElement>(null);
  const [playing, setPlaying] = useState(false);
  const [duration, setDuration] = useState(0);
  const [time, setTime] = useState(0);
  const [volume, setVolume] = useState(1);
  const [muted, setMuted] = useState(false);
  const [fullscreen, setFullscreen] = useState(false);
  const [error, setError] = useState<'load' | 'play' | 'fullscreen'>();

  const togglePlayback = useCallback(async () => {
    const video = videoRef.current;
    if (!video || video.error) return;
    if (!video.paused) {
      video.pause();
      return;
    }
    setError(undefined);
    try {
      await video.play();
    } catch (reason) {
      if (video.error) setError('load');
      else if (!(reason instanceof DOMException && reason.name === 'AbortError')) setError('play');
    }
  }, []);

  useEffect(() => {
    const video = videoRef.current;
    const stage = stageRef.current;
    function syncFullscreen() {
      setFullscreen(document.fullscreenElement === stage);
    }
    function handleFullscreenSpace(event: KeyboardEvent) {
      if (!stage || document.fullscreenElement !== stage || event.key !== ' '
        || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
      event.preventDefault();
      if (!event.repeat) void togglePlayback();
    }
    document.addEventListener('fullscreenchange', syncFullscreen);
    document.addEventListener('keydown', handleFullscreenSpace);
    return () => {
      document.removeEventListener('fullscreenchange', syncFullscreen);
      document.removeEventListener('keydown', handleFullscreenSpace);
      video?.pause();
    };
  }, [togglePlayback]);

  function seek(seconds: number) {
    const video = videoRef.current;
    if (!video) return;
    video.currentTime = seconds;
    setTime(video.currentTime);
  }

  function changeVolume(value: number) {
    const video = videoRef.current;
    if (!video) return;
    video.volume = value;
    video.muted = false;
  }

  function toggleMute() {
    const video = videoRef.current;
    if (!video) return;
    if (video.volume === 0) changeVolume(1);
    else video.muted = !video.muted;
  }

  async function toggleFullscreen() {
    const stage = stageRef.current;
    if (!stage) return;
    try {
      if (document.fullscreenElement === stage) await document.exitFullscreen();
      else await stage.requestFullscreen();
      setError((previous) => previous === 'fullscreen' ? undefined : previous);
    } catch {
      setError((previous) => previous === 'load' ? previous : 'fullscreen');
    }
  }

  const silent = muted || volume === 0;
  const position = Math.min(time, duration);
  const playLabel = playing ? 'Пауза' : 'Воспроизвести';
  const muteLabel = silent ? 'Включить звук' : 'Выключить звук';
  const fullscreenLabel = fullscreen ? 'Выйти из полноэкранного режима' : 'Во весь экран';

  return (
    <div className="result-layout">
      <figure className="result-frame">
        <figcaption>
          <strong>Видео с текстом</strong>
          <span className="result-ratio timecode">9:16{clipTime && ` · ${clipTime}`}</span>
        </figcaption>
        <div className="video-stage" ref={stageRef}>
          <video
            className="result-video"
            ref={videoRef}
            playsInline
            preload="metadata"
            src={videoUrl}
            poster={poster}
            aria-label={trackName ? `Видео с текстом песни ${trackName}` : 'Видео с текстом песни'}
            onClick={() => void togglePlayback()}
            onDurationChange={({ currentTarget }) => setDuration(Number.isFinite(currentTarget.duration) ? currentTarget.duration : 0)}
            onTimeUpdate={({ currentTarget }) => setTime(currentTarget.currentTime)}
            onPlay={() => setPlaying(true)}
            onPause={() => setPlaying(false)}
            onEnded={() => setPlaying(false)}
            onVolumeChange={({ currentTarget }) => {
              setVolume(currentTarget.volume);
              setMuted(currentTarget.muted);
            }}
            onError={() => {
              setPlaying(false);
              setError('load');
            }}
          />
          <div className="video-controls" role="group" aria-label="Управление видео">
            <div className="video-actions">
              <button className="media-control" type="button" disabled={error === 'load'}
                aria-label={playLabel} title={playLabel} onClick={() => void togglePlayback()}>
                <span aria-hidden="true" className={playing ? 'audio-icon-pause' : 'audio-icon-play'} />
              </button>
              <span className="video-clock timecode" aria-hidden="true">
                {formatTime(position)} / {duration ? formatTime(duration) : '–:––'}
              </span>
              <div className="media-sound">
                <button className="media-control" type="button" disabled={error === 'load'}
                  aria-label={muteLabel} title={muteLabel} onClick={toggleMute}>
                  <span aria-hidden="true" className={silent ? 'media-sound-icon is-muted' : 'media-sound-icon'} />
                </button>
                <input
                  className="media-range media-volume" type="range" min={0} max={1} step={0.05}
                  value={silent ? 0 : volume} disabled={error === 'load'} aria-label="Громкость"
                  aria-valuetext={`${Math.round((silent ? 0 : volume) * 100)}%`}
                  style={{ '--range-progress': `${silent ? 0 : volume * 100}%` } as CSSProperties}
                  onChange={({ currentTarget }) => changeVolume(currentTarget.valueAsNumber)}
                />
              </div>
              {document.fullscreenEnabled && (
                <button className="media-control" type="button"
                  aria-label={fullscreenLabel} title={fullscreenLabel} onClick={() => void toggleFullscreen()}>
                  <span aria-hidden="true" className={fullscreen ? 'video-screen-icon is-fullscreen' : 'video-screen-icon'} />
                </button>
              )}
            </div>
            <input
              className="media-range video-seek" type="range" min={0} max={duration || 1} step="any"
              value={position} disabled={!duration || error === 'load'}
              aria-label="Позиция воспроизведения"
              aria-valuetext={`${formatTime(position)} из ${formatTime(duration)}`}
              style={{ '--range-progress': `${duration ? position / duration * 100 : 0}%` } as CSSProperties}
              onChange={({ currentTarget }) => seek(currentTarget.valueAsNumber)}
            />
            {error && (
              <p className="field-error" role="alert">
                {error === 'fullscreen' ? 'Не удалось переключить полноэкранный режим.'
                  : error === 'load' ? 'Не удалось загрузить видео.' : 'Не удалось воспроизвести видео.'}
              </p>
            )}
          </div>
        </div>
        <p className="result-specs">{trackName ?? 'MP4 · 720 × 1280 · 30 кадр/с'}</p>
      </figure>
      {showDownloads && (mp4DownloadUrl || assDownloadUrl) && (
        <section className="panel result-downloads">
          <h2>Файлы</h2>
          <div className="result-download-actions">
            {mp4DownloadUrl && <a className="button button-primary" href={mp4DownloadUrl} download="result.mp4">Скачать MP4</a>}
            {assDownloadUrl && <a className="button" href={assDownloadUrl} download="subtitles.ass">Скачать ASS</a>}
          </div>
        </section>
      )}
    </div>
  );
}
