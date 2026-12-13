/* eslint-disable react-refresh/only-export-components -- test render helper, not a fast-refresh module */
import { type ReactElement, type ReactNode } from 'react';
import { render, type RenderOptions } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { ThemeProvider } from 'styled-components';
import { Theme } from '@radix-ui/themes';
import { theme } from '../styles';
import { AuthProvider } from '../contexts/AuthContext';
import { EventProvider } from '../contexts/EventContext';
import { FeatureFlagsProvider } from '../contexts/FeatureFlagsContext';
import { ThemeModeProvider } from '../contexts/ThemeContext';
import { NoteFocusProvider } from '../contexts/NoteFocusContext';
import { ToastProvider } from '../contexts/ToastContext';
import { NomenclatureProvider } from '../nomenclature';

interface WrapperProps {
  children: ReactNode;
}

function createTestQueryClient() {
  return new QueryClient({
    defaultOptions: {
      queries: {
        retry: false,
        gcTime: 0,
      },
    },
  });
}

function AllTheProviders({ children }: WrapperProps) {
  const queryClient = createTestQueryClient();

  return (
    <QueryClientProvider client={queryClient}>
      <ThemeProvider theme={theme}>
        <Theme>
          <ThemeModeProvider>
            <FeatureFlagsProvider>
              <NomenclatureProvider>
                <EventProvider>
                  <NoteFocusProvider>
                    <AuthProvider>
                      <ToastProvider>{children}</ToastProvider>
                    </AuthProvider>
                  </NoteFocusProvider>
                </EventProvider>
              </NomenclatureProvider>
            </FeatureFlagsProvider>
          </ThemeModeProvider>
        </Theme>
      </ThemeProvider>
    </QueryClientProvider>
  );
}

function customRender(
  ui: ReactElement,
  options?: Omit<RenderOptions, 'wrapper'>
) {
  return render(ui, { wrapper: AllTheProviders, ...options });
}

export * from '@testing-library/react';
export { customRender as render };
