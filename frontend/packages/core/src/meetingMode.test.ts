import { describe, it, expect } from 'vitest';
import {
  resolveMeetingMode,
  type TranscriptionCapabilities,
} from './meetingMode';

const VC_ONLY: TranscriptionCapabilities = {
  meeting_modes: ['video_conference'],
  default_meeting_mode: 'video_conference',
};
const BOTH: TranscriptionCapabilities = {
  meeting_modes: ['video_conference', 'in_room'],
  default_meeting_mode: 'video_conference',
};
const BOTH_IN_ROOM_DEFAULT: TranscriptionCapabilities = {
  ...BOTH,
  default_meeting_mode: 'in_room',
};

describe('resolveMeetingMode', () => {
  it('is video conference until capabilities load, whatever was saved', () => {
    expect(resolveMeetingMode('in_room', undefined)).toEqual({
      mode: 'video_conference',
      source: 'default',
      defaultMode: 'video_conference',
      inRoomAvailable: false,
    });
  });

  it('follows the deployment default when nothing is saved', () => {
    expect(resolveMeetingMode('', BOTH).mode).toBe('video_conference');
    expect(resolveMeetingMode(undefined, BOTH_IN_ROOM_DEFAULT)).toEqual({
      mode: 'in_room',
      source: 'default',
      defaultMode: 'in_room',
      inRoomAvailable: true,
    });
  });

  it('lets a saved choice override the default in either direction', () => {
    expect(resolveMeetingMode('in_room', BOTH)).toMatchObject({
      mode: 'in_room',
      source: 'user',
    });
    expect(
      resolveMeetingMode('video_conference', BOTH_IN_ROOM_DEFAULT)
    ).toMatchObject({ mode: 'video_conference', source: 'user' });
  });

  it('ignores a saved in-room choice when the deployment has it disabled', () => {
    expect(resolveMeetingMode('in_room', VC_ONLY)).toMatchObject({
      mode: 'video_conference',
      source: 'default',
      inRoomAvailable: false,
    });
  });

  it('ignores a default the deployment does not offer', () => {
    expect(
      resolveMeetingMode('', {
        meeting_modes: ['video_conference'],
        default_meeting_mode: 'in_room',
      }).mode
    ).toBe('video_conference');
  });
});
