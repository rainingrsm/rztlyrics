import { useState } from 'react';
import type { KeyboardEvent } from 'react';
import { Link } from 'react-router-dom';
import { AudioPlayer } from '../editor/AudioPlayer';
import { msToSeconds } from '../editor/time';
import { VideoResult } from '../render/VideoResult';
import clipAudio from './lipstick-clip.m4a?url';
import clipTiming from './lipstick-timings.json';
import clipVideo from './lipstick.mp4?url';
import clipPoster from './lipstick.webp?url';
import clipSubtitles from './lipstick.ass?url';

const track = {
  title: 'LIPSTICK',
  artists: 'Kai Angel, 9mice',
  duration: '2:01.6',
  clipStart: 15.8,
  clipEnd: 25.8,
};
const clipLabel = `0:${track.clipStart}–0:${track.clipEnd}`;

function TrackClip({ id, showDownloads, notice }: { id?: string; showDownloads?: boolean; notice?: string }) {
  return (
    <div id={id} className="landing-demo">
      <VideoResult
        videoUrl={clipVideo} poster={clipPoster} showDownloads={showDownloads}
        mp4DownloadUrl={clipVideo} assDownloadUrl={clipSubtitles}
        trackName={`${track.artists} — ${track.title}`} clipTime={clipLabel}
      />
      {notice && <p className="muted landing-demo-notice">{notice}</p>}
    </div>
  );
}

const previewTabs = [
  { id: 'track', label: 'Трек' },
  { id: 'timings', label: 'Тайминги' },
  { id: 'settings', label: 'Настройки' },
];

function PreviewAudio({ timings = false }: { timings?: boolean }) {
  return (
    <div className="cabinet-example-panel cabinet-example-audio">
      <strong>{timings ? 'Аудиодорожка' : `${track.artists} — ${track.title}`}</strong>
      <AudioPlayer audioUrl={clipAudio} />
      {timings
        ? <p className="muted cabinet-example-track">{track.artists} — {track.title}</p>
        : <p className="muted cabinet-example-track timecode">Фрагмент · {clipLabel}</p>}
      <p className="muted cabinet-example-track timecode">Полный трек · {track.duration}</p>
    </div>
  );
}

function PreviewTimings() {
  return (
    <div className="cabinet-example-grid">
      <PreviewAudio timings />
      <div className="cabinet-example-panel">
        <table>
          <caption>Время строк</caption>
          <thead><tr><th scope="col">Строка</th><th scope="col">Начало, с</th><th scope="col">Конец, с</th></tr></thead>
          <tbody>
            {clipTiming.lines.map(({ id, text, start_ms, end_ms }) => (
              <tr key={id}>
                <td>{text}</td>
                <td className="timecode">{msToSeconds(start_ms)}</td>
                <td className="timecode">{msToSeconds(end_ms)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function CabinetPreview() {
  const [activeTab, setActiveTab] = useState('timings');

  function moveTab(event: KeyboardEvent<HTMLButtonElement>, index: number) {
    const count = previewTabs.length;
    let nextIndex: number;
    switch (event.key) {
      case 'ArrowLeft':
      case 'ArrowUp': nextIndex = (index - 1 + count) % count; break;
      case 'ArrowRight':
      case 'ArrowDown': nextIndex = (index + 1) % count; break;
      case 'Home': nextIndex = 0; break;
      case 'End': nextIndex = count - 1; break;
      default: return;
    }
    event.preventDefault();
    const { id } = previewTabs[nextIndex];
    setActiveTab(id);
    event.currentTarget.parentElement?.querySelector<HTMLButtonElement>(`#preview-tab-${id}`)?.focus();
  }

  return (
    <div className="cabinet-example">
      <div className="cabinet-example-sidebar">
        <span className="example-brand"><strong>RZT</strong> Lyrics</span>
        <div className="cabinet-example-tabs" role="tablist" aria-label="Этапы проекта">
          {previewTabs.map(({ id, label }, index) => (
            <button
              key={id}
              id={`preview-tab-${id}`}
              type="button"
              role="tab"
              aria-selected={activeTab === id}
              aria-controls={`preview-panel-${id}`}
              tabIndex={activeTab === id ? 0 : -1}
              onClick={() => setActiveTab(id)}
              onKeyDown={(event) => moveTab(event, index)}
            >{label}</button>
          ))}
        </div>
      </div>
      <div className="cabinet-example-work">
        {previewTabs.map(({ id, label }) => (
          <div
            key={id}
            id={`preview-panel-${id}`}
            role="tabpanel"
            aria-labelledby={`preview-tab-${id}`}
            hidden={activeTab !== id}
            tabIndex={0}
          >
            {activeTab === id && (
              <>
                <h3 className="cabinet-example-title">{label}</h3>
                {id === 'track' && (
                  <div className="cabinet-example-grid">
                    <PreviewAudio />
                    <TrackClip />
                  </div>
                )}
                {id === 'timings' && <PreviewTimings />}
                {id === 'settings' && (
                  <p className="cabinet-example-panel muted">Настройки оформления видео, цензуры и анимации появятся позже.</p>
                )}
              </>
            )}
          </div>
        ))}
      </div>
    </div>
  );
}

export function LandingPage() {
  return (
    <main className="public-container">
      <section className="landing-hero" aria-labelledby="landing-title">
        <div className="landing-copy">
          <h1 id="landing-title">Твой трек.<br /><span>Твои строки.</span></h1>
          <p>Создавайте вертикальные видео с текстом песни. Загрузите трек, отметьте время каждой строки и скачайте MP4.</p>
          <div className="actions">
            <Link className="button button-primary" to="/register">Создать аккаунт</Link>
            <Link className="button" to="/cabinet">В кабинет</Link>
          </div>
        </div>
        <TrackClip
          id="lipstick-clip"
          showDownloads={false}
          notice="Аудио использовано в ознакомительных целях, может быть удалено по просьбе правообладателя"
        />
      </section>
      <section className="landing-cabinet" aria-labelledby="cabinet-preview-title">
        <div className="landing-section-heading">
          <h2 id="cabinet-preview-title">В личном кабинете</h2>
          <p className="muted">Слушайте трек и выставляйте тайминги строк в одном редакторе.</p>
        </div>
        <CabinetPreview />
      </section>
      <footer className="landing-footer">
        <span>RZT Lyrics</span>
        <Link to="/cabinet">В кабинет</Link>
      </footer>
    </main>
  );
}
