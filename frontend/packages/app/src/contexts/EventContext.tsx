import {
  createContext,
  useContext,
  useEffect,
  useState,
  useRef,
  useCallback,
  type ReactNode,
} from 'react';
import {
  DNAEventClient,
  createEventClient,
  setDefaultEventClient,
  type EventType,
  type DNAEvent,
  type EventCallback,
} from '@dna/core';
import { apiHandler } from '../api';
import { useOptionalAuth } from './AuthContext';

export type { EventType, DNAEvent, EventCallback };

interface EventContextValue {
  client: DNAEventClient | null;
  isConnected: boolean;
  connectionError: Error | null;
  subscribe: <T = unknown>(
    eventType: EventType,
    callback: EventCallback<T>
  ) => () => void;
}

const EventContext = createContext<EventContextValue | null>(null);

const WEBSOCKET_URL =
  import.meta.env.VITE_WS_URL || 'ws://localhost:8000/ws';

interface EventProviderProps {
  children: ReactNode;
}

export function EventProvider({ children }: EventProviderProps) {
  const [isConnected, setIsConnected] = useState(false);
  const [connectionError, setConnectionError] = useState<Error | null>(null);
  const clientRef = useRef<DNAEventClient | null>(null);

  useEffect(() => {
    const client = createEventClient({
      wsURL: WEBSOCKET_URL,
      debug: import.meta.env.DEV,
      getAuthToken: () => apiHandler.getUser()?.token ?? null,
    });

    clientRef.current = client;
    setDefaultEventClient(client);

    const unsubscribe = client.onConnectionStateChange((connected, error) => {
      setIsConnected(connected);
      setConnectionError(error ?? null);
    });

    return () => {
      unsubscribe();
      client.disconnect();
      clientRef.current = null;
    };
  }, []);

  // Connect only while someone is signed in, since the server refuses the
  // socket without a token; reconnect when the user changes.
  const auth = useOptionalAuth();
  const hasAuth = auth !== null;
  const userEmail = auth?.user?.email ?? null;
  useEffect(() => {
    const client = clientRef.current;
    if (!client) return;
    if (hasAuth && !userEmail) {
      client.disconnect();
      return;
    }
    client.reconnect();
  }, [hasAuth, userEmail]);

  const subscribe = useCallback(
    <T = unknown,>(
      eventType: EventType,
      callback: EventCallback<T>
    ): (() => void) => {
      if (!clientRef.current) {
        return () => {};
      }
      return clientRef.current.subscribe<T>(eventType, callback);
    },
    []
  );

  return (
    <EventContext.Provider
      value={{
        client: clientRef.current,
        isConnected,
        connectionError,
        subscribe,
      }}
    >
      {children}
    </EventContext.Provider>
  );
}

export function useEventContext(): EventContextValue {
  const context = useContext(EventContext);
  if (!context) {
    throw new Error('useEventContext must be used within an EventProvider');
  }
  return context;
}

export function useEventClient(): DNAEventClient | null {
  const { client } = useEventContext();
  return client;
}
