import {lazy, type ReactNode} from 'react';
import RecordingPage from '@site/src/components/LiveNoteFlowDemo/RecordingPage';

const NoteQcFlowDemo = lazy(
  () => import('@site/src/components/LiveNoteQcFlowDemo/NoteQcFlowDemo'),
);

/**
 * Plays the Note QC flow by itself, for a screen recording. Query
 * parameters are RecordingPage's.
 */
export default function NoteQcPage(): ReactNode {
  return (
    <RecordingPage title="DNA Note QC">
      {(options) => <NoteQcFlowDemo {...options} />}
    </RecordingPage>
  );
}
