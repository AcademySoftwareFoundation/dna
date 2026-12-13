import {lazy, type ReactNode} from 'react';
import RecordingPage from '@site/src/components/LiveNoteFlowDemo/RecordingPage';

const NoteFlowDemo = lazy(() => import('@site/src/components/LiveNoteFlowDemo/NoteFlowDemo'));

/**
 * Plays the transcription and AI note flow by itself, for a screen
 * recording. Query parameters are RecordingPage's.
 */
export default function NoteFlowPage(): ReactNode {
  return (
    <RecordingPage title="DNA note flow">
      {(options) => <NoteFlowDemo {...options} />}
    </RecordingPage>
  );
}
