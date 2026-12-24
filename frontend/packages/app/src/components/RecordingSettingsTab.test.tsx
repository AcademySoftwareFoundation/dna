import { describe, it, expect, vi, afterEach } from 'vitest';
import userEvent from '@testing-library/user-event';
import type { UserSettings } from '@dna/core';
import { render, screen } from '../test/render';
import { RecordingSettingsTab } from './RecordingSettingsTab';
import { apiHandler } from '../api';

const config = { root: '/recordings', allow_any_path: false };

function settings(recording_folder: string): UserSettings {
  return { user_email: 'u@test.com', recording_folder } as UserSettings;
}

describe('RecordingSettingsTab', () => {
  afterEach(() => {
    localStorage.clear();
    vi.restoreAllMocks();
  });

  it('turns the feature off and on, and remembers it', async () => {
    vi.spyOn(apiHandler, 'getUserSettings').mockResolvedValue(settings(''));
    render(
      <RecordingSettingsTab inRoom userEmail="u@test.com" config={config} />
    );

    const toggle = screen.getByRole('switch', { name: 'Enable Feature' });
    expect(toggle).toBeChecked();
    await userEvent.click(toggle);

    expect(toggle).not.toBeChecked();
    expect(localStorage.getItem('dna-recording-enabled')).toBe('false');
    expect(screen.getByLabelText('Recording location')).toBeDisabled();

    await userEvent.click(toggle);
    expect(localStorage.getItem('dna-recording-enabled')).toBe('true');
    expect(screen.getByLabelText('Recording location')).toBeEnabled();
  });

  it('loads the saved location and saves a new one', async () => {
    vi.spyOn(apiHandler, 'getUserSettings').mockResolvedValue(
      settings('dailies')
    );
    const save = vi
      .spyOn(apiHandler, 'upsertUserSettings')
      .mockResolvedValue(settings('reviews'));
    render(
      <RecordingSettingsTab inRoom userEmail="u@test.com" config={config} />
    );

    const field = await screen.findByDisplayValue('dailies');
    const button = screen.getByRole('button', { name: 'Save' });
    expect(button).toBeDisabled();

    await userEvent.clear(field);
    await userEvent.type(field, ' reviews ');
    await userEvent.click(button);

    expect(save).toHaveBeenCalledWith({
      userEmail: 'u@test.com',
      data: { recording_folder: 'reviews' },
    });
    expect(await screen.findByRole('status')).toHaveTextContent(
      'New recordings will go to reviews.'
    );
  });

  it('shows why the server refused a location', async () => {
    vi.spyOn(apiHandler, 'getUserSettings').mockResolvedValue(settings(''));
    vi.spyOn(apiHandler, 'upsertUserSettings').mockRejectedValue({
      response: {
        status: 422,
        data: { detail: 'The recording location must be inside /recordings' },
      },
    });
    render(
      <RecordingSettingsTab inRoom userEmail="u@test.com" config={config} />
    );

    await userEvent.type(
      screen.getByLabelText('Recording location'),
      '/etc/passwd'
    );
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'The recording location must be inside /recordings'
    );
  });

  it('asks for a full path when any path is allowed', () => {
    vi.spyOn(apiHandler, 'getUserSettings').mockResolvedValue(settings(''));
    render(
      <RecordingSettingsTab
        inRoom
        userEmail="u@test.com"
        config={{ root: '/recordings', allow_any_path: true }}
      />
    );
    expect(screen.getByText(/Give its full path/)).toBeInTheDocument();
  });
});
