import { LIMITS } from '../../shared/limits';
import type { LyricLine, WordTiming } from '../../shared/types/project';
import { hasWordTimings, timingWords } from './words';

export interface TimingIssue { field: string; message: string }

// eslint-disable-next-line no-control-regex -- Python's str.strip() also removes U+001C to U+001F.
const blank = /^[\p{White_Space}\u001c-\u001f]*$/u;

function validMilliseconds(value: number): boolean {
  return Number.isSafeInteger(value) && value >= 0;
}

function validateWords(
  timings: WordTiming[], line: LyricLine, field: string, durationMs: number | null, forRender: boolean,
): TimingIssue[] {
  if (timings.length !== timingWords(line.text).length) {
    return [{ field, message: 'Количество интервалов должно совпадать с количеством слов.' }];
  }

  const issues: TimingIssue[] = [];
  let previousBoundary = 0;
  timings.forEach(({ start_ms: start, end_ms: end }, index) => {
    const word = `${field}[${index}]`;
    const startField = `${word}.start_ms`;
    const endField = `${word}.end_ms`;

    function validateBoundary(value: number | null, name: string, label: string) {
      if (value === null) {
        if (forRender) issues.push({ field: name, message: `Укажите ${label} слова.` });
      } else if (!validMilliseconds(value)) {
        issues.push({ field: name, message: 'Укажите целое неотрицательное число миллисекунд.' });
      } else if (durationMs !== null && value > durationMs) {
        issues.push({ field: name, message: 'Время слова выходит за длительность аудио.' });
      } else if ((line.start_ms !== null && value < line.start_ms) || (line.end_ms !== null && value > line.end_ms)) {
        issues.push({ field: name, message: 'Время слова должно быть внутри интервала строки.' });
      } else if (value < previousBoundary) {
        issues.push({ field: name, message: 'Слова должны идти по порядку и не пересекаться.' });
      }
    }

    validateBoundary(start, startField, 'начало');
    validateBoundary(end, endField, 'конец');
    if (start !== null && end !== null && validMilliseconds(start) && validMilliseconds(end)
      && end - start < LIMITS.minWordDurationMs) {
      issues.push({ field: endField, message: 'Конец слова должен быть хотя бы на 0,04 с позже начала.' });
    }
    previousBoundary = Math.max(previousBoundary, start !== null && validMilliseconds(start) ? start : 0,
      end !== null && validMilliseconds(end) ? end : 0);
  });
  return issues;
}

function validateLines(lines: LyricLine[], durationMs: number | null, forRender: boolean): TimingIssue[] {
  const issues: TimingIssue[] = [];
  const knownDuration = durationMs !== null && Number.isSafeInteger(durationMs) && durationMs >= 0 ? durationMs : null;
  if (forRender && (knownDuration === null
    || knownDuration < LIMITS.minDurationMs || knownDuration > LIMITS.maxDurationMs)) {
    issues.push({ field: 'duration_ms', message: 'Загрузите аудио длительностью от 5 до 60 секунд.' });
  }
  if (lines.length > LIMITS.maxLines || (forRender && lines.length === 0)) {
    const message = forRender ? `Нужно от 1 до ${LIMITS.maxLines} строк.` : `Нужно не больше ${LIMITS.maxLines} строк.`;
    issues.push({ field: 'lines', message });
  }

  const ids = new Set<string>();
  let previousEnd = 0;
  lines.forEach((line, index) => {
    const field = `lines[${index}]`;
    if (blank.test(line.id) || [...line.id].length > LIMITS.maxLineIdLength || ids.has(line.id)) {
      issues.push({ field: `${field}.id`, message: 'Нужен уникальный непустой идентификатор длиной до 64 символов.' });
    }
    ids.add(line.id);
    if (blank.test(line.text) || [...line.text].length > LIMITS.maxTextLength) {
      issues.push({ field: `${field}.text`, message: 'Нужен непустой текст длиной до 120 символов.' });
    }

    const { start_ms: start, end_ms: end, word_timings: timings } = line;
    const validStart = start === null || validMilliseconds(start);
    const validEnd = end === null || validMilliseconds(end);
    const wordMode = timings != null && hasWordTimings(timings);
    if (!validStart) {
      issues.push({ field: `${field}.start_ms`, message: 'Начало должно быть целым неотрицательным числом миллисекунд.' });
    } else if (start !== null && knownDuration !== null && start > knownDuration) {
      issues.push({ field: `${field}.start_ms`, message: 'Начало строки выходит за длительность аудио.' });
    }
    if (!validEnd) {
      issues.push({ field: `${field}.end_ms`, message: 'Конец должен быть целым неотрицательным числом миллисекунд.' });
    } else if (end !== null && knownDuration !== null && end > knownDuration) {
      issues.push({ field: `${field}.end_ms`, message: 'Конец строки выходит за длительность аудио.' });
    }
    if (!validStart || !validEnd) return;
    if (start !== null && end !== null && end - start < (wordMode ? LIMITS.minWordDurationMs : LIMITS.minLineDurationMs)) {
      const message = wordMode ? 'Интервал строки должен быть не короче 0,04 с.' : 'Конец должен идти как минимум на 0,1 с позже начала.';
      issues.push({ field: `${field}.end_ms`, message });
    }
    let effectiveStart = start;
    let effectiveEnd = end;
    if (wordMode) {
      const wordIssues = validateWords(timings, line, `${field}.word_timings`, knownDuration, forRender);
      issues.push(...wordIssues);
      if (wordIssues.length) return;
      effectiveStart ??= timings[0].start_ms;
      effectiveEnd ??= timings[timings.length - 1].end_ms;
    }
    if (effectiveStart === null || effectiveEnd === null) {
      if (forRender) issues.push({ field, message: 'Укажите начало и конец строки.' });
      return;
    }
    if (!forRender) return;
    if (effectiveStart < previousEnd) {
      issues.push({
        field: wordMode && start === null ? `${field}.word_timings[0].start_ms` : `${field}.start_ms`,
        message: 'Строки должны идти по порядку и не пересекаться.',
      });
    }
    previousEnd = Math.max(previousEnd, effectiveEnd);
  });
  return issues;
}

export function validateDraftLines(lines: LyricLine[], durationMs: number | null): TimingIssue[] {
  return validateLines(lines, durationMs, false);
}

export function validateRenderLines(lines: LyricLine[], durationMs: number | null): TimingIssue[] {
  return validateLines(lines, durationMs, true);
}
