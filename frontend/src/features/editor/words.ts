import type { WordTiming } from '../../shared/types/project';

export function timingWords(text: string): string[] {
  // eslint-disable-next-line no-control-regex -- Keep Python str.isspace() separators.
  const tokens = text.match(/[^\p{White_Space}\u001c-\u001f]+/gu) ?? [];
  const words: string[] = [];
  let leading = '';
  for (const token of tokens) {
    if (/[\p{L}\p{N}]/u.test(token)) {
      words.push(leading + token);
      leading = '';
    } else if (words.length) {
      words[words.length - 1] += ` ${token}`;
    } else {
      leading += `${token} `;
    }
  }
  return words.length ? words : leading ? [leading.slice(0, -1)] : [];
}

export function hasWordTimings(timings: WordTiming[] | null | undefined): boolean {
  return timings?.some(({ start_ms, end_ms }) => start_ms !== null || end_ms !== null) ?? false;
}
