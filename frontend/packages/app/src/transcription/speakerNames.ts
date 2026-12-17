import type { StoredSegment } from '@dna/core';

/** The distinct speaker names in a transcript, in order of first appearance. */
export function speakerNames(segments: StoredSegment[]): string[] {
  const names: string[] = [];
  for (const segment of segments) {
    const name = segment.speaker?.trim();
    if (name && !names.includes(name)) names.push(name);
  }
  return names;
}
