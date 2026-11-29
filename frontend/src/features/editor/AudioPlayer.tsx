import { useEffect, useRef, useState } from 'react';
import type { CSSProperties } from 'react';

type TimeChange = (milliseconds: number) => void;

function formatTime(seconds: number) {
  const total = Math.floor(seconds);
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, '0')}`;
}

export function AudioPlayer({ audioUrl, onTimeChange }: { audioUrl: string | null; onTimeChange?: TimeChange }) {
  if (!audioUrl) return <p className="muted">В проекте нет аудиофайла.</p>;

  return <TrackControls key={audioUrl} audioUrl={audioUrl} onTimeChange={onTimeChange} />;
}

function TrackControls({ audioUrl, onTimeChange }: { audioUrl: string; onTimeChange?: TimeChange }) {
  const audioRef = useRef<HTMLAudioElement>(null);
  const [playing, setPlaying] = useState(false);
  const [duration, setDuration] = useState(0);
  const [currentTime, setCurrentTime] = useState(0);
  const [volume, setVolume] = useState(1);
  const [muted, setMuted] = useState(false);
  const [error, setError] = useState<'load' | 'playback' | null>(null);

  useEffect(() => {
    const audio = audioRef.current;
    // An audio element can keep playing after it has been detached from the page.
    return () => audio?.pause();
  }, []);

  function reportTime() {
    const audio = audioRef.current;
    if (!audio) return;
    setCurrentTime(audio.currentTime);
    onTimeChange?.(Math.round(audio.currentTime * 1000));
  }

  function seek(seconds: number) {
    const audio = audioRef.current;
    if (!audio) return;
    audio.currentTime = seconds;
    reportTime();
  }

  async function togglePlayback() {
    const audio = audioRef.current;
    if (!audio) return;
    if (!audio.paused) {
      audio.pause();
      return;
    }

    setError(null);
    try {
      await audio.play();
    } catch (error) {
      if (audio.error) setError('load');
      else if (!(error instanceof DOMException && error.name === 'AbortError')) setError('playback');
    }
  }

  const position = Math.min(currentTime, duration);
  const timeLabel = `${formatTime(position)} / ${formatTime(duration)}`;
  const audibleVolume = muted ? 0 : volume;
  const muteLabel = audibleVolume ? 'Выключить звук' : 'Включить звук';

  return (
    <>
      <audio
        ref={audioRef}
        hidden
        preload="metadata"
        src={audioUrl}
        onDurationChange={({ currentTarget }) => setDuration(Number.isFinite(currentTarget.duration) ? currentTarget.duration : 0)}
        onLoadedMetadata={reportTime}
        onTimeUpdate={reportTime}
        onSeeked={reportTime}
        onPlay={() => setPlaying(true)}
        onPause={() => setPlaying(false)}
        onEnded={() => { setPlaying(false); reportTime(); }}
        onVolumeChange={({ currentTarget }) => {
          setVolume(currentTarget.volume);
          setMuted(currentTarget.muted);
        }}
        onError={() => { setPlaying(false); setError('load'); }}
      />
      <div className="audio-player" role="group" aria-label="Аудио проекта">
        <button
          className="media-control"
          type="button"
          aria-label={playing ? 'Пауза' : 'Воспроизвести'}
          onClick={() => void togglePlayback()}
          disabled={error === 'load'}
        >
          <span aria-hidden="true" className={playing ? 'audio-icon-pause' : 'audio-icon-play'} />
        </button>
        <span className="audio-player-clock timecode" aria-hidden="true">{timeLabel}</span>
        <div className="media-sound">
          <button className="media-control" type="button" aria-label={muteLabel} title={muteLabel}
            disabled={error === 'load'} onClick={() => {
              const audio = audioRef.current;
              if (!audio) return;
              if (!audio.volume) audio.volume = 1;
              audio.muted = Boolean(audibleVolume);
            }}>
            <span aria-hidden="true" className={audibleVolume ? 'media-sound-icon' : 'media-sound-icon is-muted'} />
          </button>
          <input
            className="media-range media-volume" type="range" min={0} max={1} step={0.05}
            value={audibleVolume} aria-label="Громкость" aria-valuetext={`${Math.round(audibleVolume * 100)}%`}
            disabled={error === 'load'}
            style={{ '--range-progress': `${audibleVolume * 100}%` } as CSSProperties}
            onChange={({ currentTarget }) => {
              const audio = audioRef.current;
              if (!audio) return;
              audio.volume = currentTarget.valueAsNumber;
              audio.muted = false;
            }}
          />
        </div>
        <input
          className="media-range audio-player-seek"
          type="range"
          aria-label="Позиция воспроизведения"
          aria-valuetext={timeLabel}
          min={0}
          max={duration || 1}
          step="any"
          value={position}
          disabled={!duration || error === 'load'}
          style={{ '--range-progress': `${duration ? position / duration * 100 : 0}%` } as CSSProperties}
          onChange={({ currentTarget }) => seek(currentTarget.valueAsNumber)}
        />
      </div>
      {error && (
        <p className="field-error" role="alert">
          {error === 'load' ? 'Не удалось загрузить аудио проекта.' : 'Не удалось воспроизвести аудио проекта.'}
        </p>
      )}
    </>
  );
}
