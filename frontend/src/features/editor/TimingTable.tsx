import { Fragment } from 'react';
import type { LyricLine, WordTiming } from '../../shared/types/project';
import { FieldError } from '../../shared/ui/FieldError';
import { msToSeconds } from './time';
import { TimingField } from './TimingField';
import { updateLine } from './updateLine';
import type { TimingIssue } from './validation';
import { hasWordTimings, timingWords } from './words';
import './wordTimings.css';

export function TimingTable({ lines, durationMs, currentTimeMs, issues, openWordLineId, onOpenWordLine, onTimingInput, onChange }: {
  lines: LyricLine[];
  durationMs: number | null;
  currentTimeMs: number | null;
  issues: TimingIssue[];
  openWordLineId: string | undefined;
  onOpenWordLine: (id: string | undefined) => void;
  onTimingInput: () => void;
  onChange: (lines: LyricLine[]) => void;
}) {
  const issuesByField = new Map(issues.map(({ field, message }) => [field, message]));

  return (
    <div className="table-scroll" role="region" aria-labelledby="timing-table-title" tabIndex={0}>
      <table className="timing-table">
        <caption id="timing-table-title">
          Время строк{durationMs !== null && <span className="muted"> · аудио {msToSeconds(durationMs)} с</span>}
        </caption>
        <thead>
          <tr><th scope="col">Строка</th><th scope="col">Начало, с</th><th scope="col">Конец, с</th><th scope="col">Действия</th></tr>
        </thead>
        <tbody>
          {lines.length === 0 && <tr><td colSpan={4}>Строк пока нет.</td></tr>}
          {lines.map((line, index) => {
            const rowNumber = index + 1;
            const field = `lines[${index}]`;
            const textId = `timing-text-${rowNumber}`;
            const textError = issuesByField.get(`${field}.text`) ?? issuesByField.get(`${field}.id`);
            const startError = issuesByField.get(`${field}.start_ms`) ?? issuesByField.get(field);
            const words = timingWords(line.text);
            const wordMode = hasWordTimings(line.word_timings);
            const isOpen = openWordLineId === line.id && words.length > 0;
            const toggleId = `timing-words-${rowNumber}`;
            const panelId = `${toggleId}-panel`;
            const wordsError = issuesByField.get(`${field}.word_timings`);
            const wordsHintId = `${toggleId}-hint`;
            const textDescription = [textError && `${textId}-error`, wordMode && wordsHintId].filter(Boolean).join(' ');

            function changeWord(wordIndex: number, key: keyof WordTiming, value: number | null) {
              const timings = words.map((_, index) => line.word_timings?.[index] ?? { start_ms: null, end_ms: null });
              timings[wordIndex] = { ...timings[wordIndex], [key]: value };
              onChange(updateLine(lines, line.id, { word_timings: timings }));
            }

            return (
              <Fragment key={line.id}>
                <tr>
                  <td>
                    <textarea
                      id={textId}
                      rows={2}
                      aria-label={`Текст строки ${rowNumber}`}
                      value={line.text}
                      aria-invalid={Boolean(textError)}
                      aria-describedby={textDescription || undefined}
                      onChange={(event) => onChange(updateLine(lines, line.id, { text: event.target.value }))}
                    />
                    <FieldError id={`${textId}-error`} message={textError} />
                    <button
                      id={toggleId}
                      className="button button-small word-timing-toggle"
                      type="button"
                      disabled={!words.length}
                      aria-label={`Тайминги слов строки ${rowNumber}`}
                      aria-expanded={isOpen}
                      aria-controls={isOpen ? panelId : undefined}
                      aria-describedby={wordsError ? `${toggleId}-error` : undefined}
                      onClick={() => onOpenWordLine(isOpen ? undefined : line.id)}
                    >Тайминги слов</button>
                    <FieldError id={`${toggleId}-error`} message={wordsError} />
                    {wordMode && <p className="muted lyrics-help" id={wordsHintId}>Изменение слов сбрасывает их тайминги.</p>}
                  </td>
                  <td>
                    <TimingField
                      id={`timing-start-${rowNumber}`}
                      label={`Начало строки ${rowNumber}`}
                      valueMs={line.start_ms}
                      currentTimeMs={currentTimeMs}
                      issue={startError}
                      onInput={onTimingInput}
                      onChange={(start_ms) => onChange(updateLine(lines, line.id, { start_ms }))}
                    />
                  </td>
                  <td>
                    <TimingField
                      id={`timing-end-${rowNumber}`}
                      label={`Конец строки ${rowNumber}`}
                      valueMs={line.end_ms}
                      currentTimeMs={currentTimeMs}
                      issue={issuesByField.get(`${field}.end_ms`)}
                      onInput={onTimingInput}
                      onChange={(end_ms) => onChange(updateLine(lines, line.id, { end_ms }))}
                    />
                  </td>
                  <td>
                    <button
                      className="button button-small button-quiet"
                      type="button"
                      aria-label={`Удалить строку ${rowNumber}`}
                      onClick={() => onChange(lines.filter(({ id }) => id !== line.id))}
                    >Удалить</button>
                  </td>
                </tr>
                {isOpen && (
                  <tr>
                    <td colSpan={4}>
                      <div className="word-timings" role="group" id={panelId} aria-labelledby={toggleId} key={JSON.stringify(words)}>
                        <p className="muted lyrics-help">Заполните начало и конец каждого слова или оставьте все поля пустыми, чтобы использовать время строки.</p>
                        <div className="word-timing-row muted" aria-hidden="true"><span>Слово</span><span>Начало, с</span><span>Конец, с</span></div>
                        {words.map((word, wordIndex) => {
                          const wordNumber = wordIndex + 1;
                          const wordField = `${field}.word_timings[${wordIndex}]`;
                          const timing = line.word_timings?.[wordIndex];
                          const label = `слова ${wordNumber} «${word}», строка ${rowNumber}`;
                          return (
                            <div key={wordNumber} className="word-timing-row">
                              <span>{word}</span>
                              <div>
                                <TimingField
                                  id={`timing-word-start-${rowNumber}-${wordNumber}`}
                                  label={`Начало ${label}`}
                                  valueMs={timing?.start_ms ?? null}
                                  currentTimeMs={currentTimeMs}
                                  issue={issuesByField.get(`${wordField}.start_ms`)}
                                  onInput={onTimingInput}
                                  onChange={(start) => changeWord(wordIndex, 'start_ms', start)}
                                />
                              </div>
                              <div>
                                <TimingField
                                  id={`timing-word-end-${rowNumber}-${wordNumber}`}
                                  label={`Конец ${label}`}
                                  valueMs={timing?.end_ms ?? null}
                                  currentTimeMs={currentTimeMs}
                                  issue={issuesByField.get(`${wordField}.end_ms`)}
                                  onInput={onTimingInput}
                                  onChange={(end) => changeWord(wordIndex, 'end_ms', end)}
                                />
                              </div>
                            </div>
                          );
                        })}
                        {wordMode && (
                          <button
                            className="button button-small button-quiet"
                            type="button"
                            onClick={() => {
                              onChange(updateLine(lines, line.id, { word_timings: null }));
                              onOpenWordLine(undefined);
                              document.getElementById(toggleId)?.focus();
                            }}
                          >Сбросить тайминги слов</button>
                        )}
                      </div>
                    </td>
                  </tr>
                )}
              </Fragment>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
