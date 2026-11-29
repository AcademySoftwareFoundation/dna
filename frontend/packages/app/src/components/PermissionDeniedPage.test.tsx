import { describe, it, expect, vi } from 'vitest';
import userEvent from '@testing-library/user-event';
import { render, screen } from '../test/render';
import { PermissionDeniedPage } from './PermissionDeniedPage';

describe('PermissionDeniedPage', () => {
  it('tells the user access was denied', () => {
    render(<PermissionDeniedPage onBack={vi.fn()} onSignOut={vi.fn()} />);
    expect(screen.getByRole('alert')).toHaveTextContent('Permission denied');
  });

  it('goes back to project selection', async () => {
    const onBack = vi.fn();
    render(<PermissionDeniedPage onBack={onBack} onSignOut={vi.fn()} />);
    await userEvent.click(
      screen.getByRole('button', { name: 'Choose another project' })
    );
    expect(onBack).toHaveBeenCalledOnce();
  });

  it('signs out', async () => {
    const onSignOut = vi.fn();
    render(<PermissionDeniedPage onBack={vi.fn()} onSignOut={onSignOut} />);
    await userEvent.click(screen.getByRole('button', { name: 'Sign out' }));
    expect(onSignOut).toHaveBeenCalledOnce();
  });
});
