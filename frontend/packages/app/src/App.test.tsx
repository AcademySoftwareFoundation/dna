import { describe, it, expect, vi } from 'vitest';
import { act, render, screen } from './test/render';
import App from './App';
import { apiHandler } from './api';

describe('App', () => {
  it('should render the app', () => {
    render(<App />);
    expect(document.body).toBeInTheDocument();
  });

  it('should render the project selector initially', () => {
    render(<App />);
    expect(screen.getByText('Welcome to DNA')).toBeInTheDocument();
    expect(screen.getByPlaceholderText('you@example.com')).toBeInTheDocument();
  });

  it('shows the permission-denied page when the API answers 403', () => {
    const register = vi.spyOn(apiHandler, 'setForbiddenHandler');
    render(<App />);
    const onForbidden = register.mock.calls
      .map((call) => call[0])
      .filter(Boolean)
      .pop() as () => void;

    act(() => onForbidden());

    expect(screen.getByRole('alert')).toHaveTextContent('Permission denied');
    register.mockRestore();
  });

  it('forgets the remembered selection when leaving the permission-denied page', () => {
    for (const store of [localStorage, sessionStorage]) {
      store.setItem('dna_selected_project', '{"id":"85"}');
      store.setItem(
        'dna_selected_playlist',
        '{"userEmail":"a@b.com","projectId":"85","playlistId":"9"}'
      );
    }
    const register = vi.spyOn(apiHandler, 'setForbiddenHandler');
    render(<App />);
    const onForbidden = register.mock.calls
      .map((call) => call[0])
      .filter(Boolean)
      .pop() as () => void;
    act(() => onForbidden());

    act(() =>
      screen.getByRole('button', { name: 'Choose another project' }).click()
    );

    expect(localStorage.getItem('dna_selected_project')).toBeNull();
    expect(localStorage.getItem('dna_selected_playlist')).toBeNull();
    expect(sessionStorage.getItem('dna_selected_project')).toBeNull();
    expect(sessionStorage.getItem('dna_selected_playlist')).toBeNull();
    register.mockRestore();
  });

  it('keeps the remembered project when the user signs out', () => {
    localStorage.setItem('dna_selected_project', '{"id":"85"}');
    const register = vi.spyOn(apiHandler, 'setForbiddenHandler');
    render(<App />);
    const onForbidden = register.mock.calls
      .map((call) => call[0])
      .filter(Boolean)
      .pop() as () => void;
    act(() => onForbidden());

    act(() => screen.getByRole('button', { name: 'Sign out' }).click());

    expect(localStorage.getItem('dna_selected_project')).toBe('{"id":"85"}');
    register.mockRestore();
  });
});
