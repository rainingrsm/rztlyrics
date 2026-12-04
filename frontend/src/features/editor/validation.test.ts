import { describe, expect, it } from 'vitest';
import { validateDraftLines, validateRenderLines } from './validation';
import { msToSeconds, secondsToMs } from './time';
import { splitLyrics } from './lyrics';
import type { LyricLine } from '../../shared/types/project';
import { timingWords } from './words';

const line = (id: string, start: number | null, end: number | null): LyricLine => ({ id, text: 'Своя строка', start_ms: start, end_ms: end });

describe('контракт сохранения черновика B1', () => {
  it('разрешает пустой черновик, null, ноль и одинаковый текст', () => {
    expect(validateDraftLines([], null)).toEqual([]);
    expect(validateDraftLines([line('1', 0, null), line('2', null, 5000)], 5000)).toEqual([]);
  });

  it('проверяет заданную границу даже в неполной строке', () => {
    expect(validateDraftLines([line('1', -1, null), line('2', null, 100.5)], null).map(({ field }) => field))
      .toEqual(['lines[0].start_ms', 'lines[1].end_ms']);
    expect(validateDraftLines([line('1', 5001, null), line('2', null, 5001)], 5000).map(({ field }) => field))
      .toEqual(['lines[0].start_ms', 'lines[1].end_ms']);
    expect(validateDraftLines([line('1', 5001, null)], null)).toEqual([]);
  });

  it('отклоняет короткую или перевёрнутую пару, а пересечения проверяет при рендере', () => {
    const invalid = [line('1', 10, 5), line('2', 0, 99)];
    expect(validateDraftLines(invalid, 5000).map(({ field }) => field)).toEqual(['lines[0].end_ms', 'lines[1].end_ms']);
    const overlapping = [line('1', 0, 1000), line('2', 900, 1500)];
    expect(validateDraftLines(overlapping, 5000)).toEqual([]);
    expect(validateRenderLines(overlapping, 5000).map(({ field }) => field)).toEqual(['lines[1].start_ms']);
  });

  it('соблюдает лимит строк, Unicode-длину и запрет пустого текста в схеме B1', () => {
    const maxLines = Array.from({ length: 100 }, (_, index) => ({ ...line(String(index), null, null), text: '🎵'.repeat(120) }));
    expect(validateDraftLines(maxLines, null)).toEqual([]);
    const tooMany = [...maxLines, { ...line('1', null, null), text: '\u001c\u0085' }];
    expect(validateDraftLines(tooMany, null).map(({ field }) => field)).toEqual(['lines', 'lines[100].id', 'lines[100].text']);
  });
});

describe('контракт ручной разметки', () => {
  it('допускает смежные строки и паузы', () => {
    expect(validateRenderLines([line('1', 0, 100), line('2', 100, 500), line('3', 1000, 5000)], 5000)).toEqual([]);
  });
  it.each([
    [[line('1', null, null)]], [[line('1', -1, 500)]], [[line('1', 0, 99)]],
    [[line('1', 0, 5001)]], [[line('1', 0, 1000), line('2', 999, 2000)]],
    [[line('1', 0.5, 500)]], [[line('1', 500, 100)]],
  ])('блокирует неверные интервалы %j', (lines) => {
    expect(validateRenderLines(lines, 5000).length).toBeGreaterThan(0);
  });
  it('не допускает повторяющиеся id и пустой текст', () => {
    expect(validateRenderLines([line('1', 0, 100), { ...line('1', 100, 200), text: ' ' }], 5000).map((issue) => issue.field)).toEqual(['lines[1].id', 'lines[1].text']);
  });
  it('считает Unicode-символы как Python, а не кодовые единицы UTF-16', () => {
    expect(validateRenderLines([{ ...line('1', 0, 100), text: '🎵'.repeat(120) }], 5000)).toEqual([]);
    expect(validateRenderLines([{ ...line('1', 0, 100), text: '🎵'.repeat(121) }], 5000)).toHaveLength(1);
  });
  it('ограничивает id 64 Unicode-символами как сервер', () => {
    expect(validateRenderLines([line('🎵'.repeat(64), 0, 100)], 5000)).toEqual([]);
    expect(validateRenderLines([line('🎵'.repeat(65), 0, 100)], 5000).map((issue) => issue.field)).toEqual(['lines[0].id']);
  });
  it('пустые строки пропускаются, повторяющийся текст получает разные id', () => {
    const lines = splitLyrics(' Текст \r\n\nТекст');
    expect(lines.map((entry) => entry.text)).toEqual(['Текст', 'Текст']);
    expect(lines[0].id).not.toBe(lines[1].id);
    expect(lines.every((entry) => entry.start_ms === null && entry.end_ms === null)).toBe(true);
  });
  it('сохраняет длинную строку целиком и поддерживает разные переводы строк', () => {
    const lyrics = 'Я высоко — это запутанные мысли';
    expect(splitLyrics(`${lyrics}\rВторая строка\r\nТретья`).map(({ text }) => text))
      .toEqual([lyrics, 'Вторая строка', 'Третья']);
  });
});

describe('тайминги отдельных слов', () => {
  it('прикрепляет отдельную пунктуацию к слову и учитывает Unicode-пробелы', () => {
    expect(timingWords('—\u0085я высоко — это\u001cчто-то!')).toEqual(['— я', 'высоко —', 'это', 'что-то!']);
    expect(timingWords('♪ —')).toEqual(['♪ —']);
  });
  it('принимает полную разметку слов без границ строки и проверяет пересечение со следующей строкой', () => {
    const exact = { ...line('1', null, null), word_timings: [{ start_ms: 100, end_ms: 140 }, { start_ms: 140, end_ms: 200 }] };
    expect(validateRenderLines([exact, line('2', 200, 400)], 5000)).toEqual([]);
    expect(validateRenderLines([exact, line('2', 199, 400)], 5000).map(({ field }) => field))
      .toEqual(['lines[1].start_ms']);
    expect(validateRenderLines([{ ...exact, text: 'Слово', start_ms: 100, end_ms: 140, word_timings: exact.word_timings.slice(0, 1) }], 5000))
      .toEqual([]);
  });
  it('использует интервал строки при пустых таймингах слов и разрешает неполный черновик', () => {
    const empty = { ...line('1', 0, 500), word_timings: [{ start_ms: null, end_ms: null }, { start_ms: null, end_ms: null }] };
    expect(validateRenderLines([empty], 5000)).toEqual([]);
    const draft = { ...empty, word_timings: [{ start_ms: 0, end_ms: 100 }, { start_ms: 100, end_ms: null }] };
    expect(validateDraftLines([draft], 5000)).toEqual([]);
    const short = { ...empty, end_ms: 39, word_timings: [{ start_ms: 0, end_ms: null }, empty.word_timings[1]] };
    expect(validateDraftLines([short], 5000).map(({ field }) => field)).toEqual(['lines[0].end_ms']);
    expect(validateRenderLines([draft], 5000).map(({ field }) => field)).toEqual(['lines[0].word_timings[1].end_ms']);
  });
  it('проверяет число слов, порядок и известные границы', () => {
    const overlapping = { ...line('1', 0, 500), word_timings: [{ start_ms: 0, end_ms: 200 }, { start_ms: 160, end_ms: 600 }] };
    expect(validateDraftLines([overlapping], 5000).map(({ field }) => field))
      .toEqual(['lines[0].word_timings[1].start_ms', 'lines[0].word_timings[1].end_ms']);
    expect(validateRenderLines([{ ...overlapping, text: 'Одно' }], 5000).map(({ field }) => field))
      .toEqual(['lines[0].word_timings']);
  });
});

describe('перевод времени', () => {
  it('различает незаданное время и ноль', () => {
    expect(secondsToMs(' ')).toBeNull();
    expect(secondsToMs('0')).toBe(0);
    expect(msToSeconds(null)).toBe('');
  });
  it('принимает десятичную запятую и не теряет 0,01 секунды', () => {
    expect(secondsToMs('1,01')).toBe(1010);
    expect(msToSeconds(1010)).toBe('1.01');
  });
  it('сохраняет точное целое время API при обратном преобразовании', () => {
    expect(secondsToMs(msToSeconds(1001))).toBe(1001);
  });
  it.each(['-1', '1e3', 'NaN', 'Infinity', '0x10', '1.0001'])('отклоняет %s', (value) => {
    expect(() => secondsToMs(value)).toThrow();
  });
});
