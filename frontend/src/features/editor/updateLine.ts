import type { LyricLine } from '../../shared/types/project';
import { timingWords } from './words';

export function updateLine(
  lines: readonly LyricLine[],
  lineId: string,
  patch: Partial<Pick<LyricLine, 'text' | 'start_ms' | 'end_ms' | 'word_timings'>>,
): LyricLine[] {
  const lineIndex = lines.findIndex((line) => line.id === lineId);
  if (lineIndex === -1) throw new Error(`Строка с ID «${lineId}» не найдена.`);

  return lines.map((line, index) => {
    if (index !== lineIndex) return line;

    // Undefined leaves a field unchanged. Null clears a timestamp, and zero is a valid timestamp.
    const next = {
      ...line,
      text: patch.text ?? line.text,
      start_ms: patch.start_ms === undefined ? line.start_ms : patch.start_ms,
      end_ms: patch.end_ms === undefined ? line.end_ms : patch.end_ms,
    };
    if (patch.word_timings !== undefined) {
      next.word_timings = patch.word_timings;
    } else if (line.word_timings && next.text !== line.text) {
      const edgePunctuation = /^[^\p{L}\p{M}\p{N}]+|[^\p{L}\p{M}\p{N}]+$/gu;
      const identity = (word: string) => word.replace(edgePunctuation, '').toLowerCase();
      const oldWords = timingWords(line.text).map(identity);
      const newWords = timingWords(next.text).map(identity);
      if (oldWords.length !== newWords.length || oldWords.some((word, i) => word !== newWords[i])) {
        next.word_timings = null;
      }
    }
    return next;
  });
}
